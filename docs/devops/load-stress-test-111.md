# Uji beban dan uji tekanan `POST /v1/routes` (issue #111) — laporan uji 1 Desember 2026

Issue #111. Uji pertama dijalankan 1 Desember 2026 pukul 13.11–13.24 UTC (20.11–20.24 WIB) terhadap gateway
produksi GCP di commit `5f25053` (merge PR #131). Alat uji: [`tests/load/`](../../tests/load/README.md). Hasil mentah:
[`tests/load/results/20261201T131145Z/`](../../tests/load/results/20261201T131145Z).

**Ringkasan.** Uji **dihentikan di tengah fase *normal*** (1 req/s). Pada fase itu 28 dari 682 permintaan
(**4,1 %**) berakhir 503, di atas batas EDO-03 (< 1 %). Semua 503 berasal dari `cache-api`, yang tidak mendapat
koneksi ke Cloud SQL dalam dua lonjakan kira-kira 30 detik, sekitar 13.17 dan 13.21 UTC. Dua lonjakan itu
bersamaan dengan kueri yang dibatalkan oleh `statement_timeout` dan lonjakan CPU serta bacaan disk Cloud SQL.

Sesuai aturan uji ("berhenti dan laporkan bila sistem berperilaku sangat berbeda dari harapan, misalnya banyak 5xx
pada 1 req/s"), fase *peak* dan *stress* **tidak dijalankan**. Laporan ini mencatat hasil sampai titik itu;
definition of done #111 belum terpenuhi seluruhnya (bagian 8).

| Fase | Laju | Permintaan | Status | p50 | p95 | Maks | Error (5xx + timeout) | EDO-02 (p95 < 60 s) | EDO-03 (error < 1 %) |
|---|---:|---:|---|---:|---:|---:|---:|---|---|
| cold (sisi klien) | 1 req/s, 60 s | 61 | 59× 200, 2× 422 | 0,31 s | 0,67 s | 0,83 s | 0 % | — | — |
| normal (log gateway, dihentikan setelah ±11,5 menit) | 1 req/s | 682 | 633× 200, 21× 422, 28× 503 | 0,26 s | 28,66 s | 39,55 s | **4,11 %** | lulus | **gagal** |
| peak | 2 req/s | tidak dijalankan | | | | | | | |
| stress | 3 req/s, ×1,5 per tahap | tidak dijalankan | | | | | | | |

Fase *normal* belum mencapai 1.000 permintaan yang disyaratkan desain. Kegagalan EDO-03-nya tetap berlaku: 28 error
dari 1.000 permintaan pun sudah 2,8 %.

## 1. Skenario, konfigurasi, dan environment

**Environment.** GCP, proyek `sippolusi`, region `asia-southeast2`. Tidak ada staging terpisah, jadi uji memakai
gateway produksi `https://gateway-87531247158.asia-southeast2.run.app`. Ukuran layanan dibaca dengan
`gcloud run services describe` dan `gcloud sql instances list` sebelum uji:

| Komponen | Ukuran | Revisi / versi saat uji |
|---|---|---|
| `gateway` (NGINX, Cloud Run) | 1 vCPU / 256 MiB, maksimal 2 instance, minimal 0 | `gateway-00021-xjr`, image `gateway:5f25053…` |
| `cache-api` (backend rute, Cloud Run) | 2 vCPU / 4 GiB, maksimal 2 instance, minimal 0; pool asyncpg 2–10 koneksi per instance | `cache-api-00026-x5v`, image `cache-api:5f25053…` |
| Cloud SQL `sippolusi-db` (PostgreSQL) | `db-g1-small` | — |
| Penyedia rute | weighted A\* (`weighted:weighted-astar-1`, bawaan sejak PR #132) | tercatat di setiap respons 200 |
| Graf | `jakarta-20261005` | — |

**Beban.** [k6](https://k6.io) `grafana/k6:2.4.0` di Docker, dijalankan oleh `tests/load/run_load.py` dari satu
laptop penguji lewat internet publik. Setiap iterasi mengirim satu `POST /v1/routes` dengan pengaturan berikut:
- model terbuka (*constant arrival rate*), jadi sistem yang melambat tidak ikut menurunkan beban;
- pasangan asal–tujuan dari 250 pasangan set uji EAI-04 (`od_pairs_eai04.json`), bergiliran;
- moda `bike`, preferensi alpha bergilir 0; 0,25; 0,5; 0,75; 1, dengan beta = 1 − alpha;
- *timeout* klien 70 detik.

**Klien.** Gateway membatasi setiap klien sekitar 20 rute per menit. Supaya uji tidak hanya mengukur *rate
limiter*, setiap permintaan membawa `gateway-proxy-token` dan `X-Sippolusi-Client-IP` sendiri dari 198.18.0.0/15
(RFC 2544). Ini meniru frontend yang meneruskan alamat browser yang berbeda. Token hanya dilewatkan lewat variabel
lingkungan dan tidak pernah dicetak atau disimpan.

**Prasyarat yang diperiksa sebelum uji** (13.00–13.07 UTC):

| Cek | Hasil |
|---|---|
| CI "CI" untuk `5f25053` di `dev`, termasuk job `deploy / gcp / deploy / cloud run` | sukses, deploy selesai 13.00.52 UTC |
| Image Cloud Run `gateway` dan `frontend` | bertag `5f25053d7289322b2745ecc31257d469bcbdca33` |
| 15 `POST /v1/routes` serentak dari satu mesin tanpa header khusus | 7× 200, 8× 429 (harapan ±6/9) |
| 15 permintaan serentak, masing-masing dengan `X-Real-IP` palsu yang berbeda | 6× 200, 9× 429: tetap dibatasi |
| `metadata.solver` pada respons 200 | `weighted` |
| `run_load.py smoke` (3 permintaan tanpa token) | 3× 200, p95 0,39 s, solver `weighted` |

**Penyimpangan dari prosedur: Data Worker dijeda.**
- **Apa yang dijeda.** Prosedur meminta uji dimulai setelah menit :30 agar tidak bertumpang tindih dengan siklus
  Data Worker (menit :15–:30). Supaya uji bisa dimulai lebih awal, job Cloud Scheduler `data-worker-hourly` dijeda
  pukul 13.11 UTC dan uji dijalankan dengan `--allow-overlap`. Saat dijeda tidak ada eksekusi Data Worker yang
  berjalan; eksekusi terakhir selesai 12.25 UTC.
- **Dampaknya.** Job dilanjutkan pukul 13.24.37 UTC. Satu siklus, 13.15 UTC, tidak dijalankan.
- **Perubahan GCP lainnya.** Tidak ada.
- **Akibatnya bagi analisis.** Selama uji tidak ada beban Data Worker pada Cloud SQL, jadi lonjakan di bagian 5
  tidak berasal dari Data Worker.

## 2. Laju dan profil beban

Dokumen Desain subbab 5.5 meminta dua profil, normal dan puncak, masing-masing minimal 1.000 permintaan setelah
pemanasan dengan laju kedatangan konstan, ditambah uji tekanan bertahap. Desain tidak menetapkan angka laju. Laju di
bawah adalah **asumsi**, dibatasi oleh waktu uji (kurang dari 1 jam di antara dua siklus Data Worker):

| Fase | Laju | Durasi | Alasan |
|---|---|---|---|
| `cold` | 1 req/s | 60 s | langsung setelah layanan diam, tanpa pemanasan: kontras efek *warm-up* |
| `normal` | 1 req/s (3.600 rute/jam) | ≥ 1.000 permintaan (1.010 s) | beban harian yang wajar untuk satu kota |
| `peak` | 2 req/s (7.200 rute/jam) | ≥ 1.000 permintaan (510 s) | dua kali normal, jam berangkat/pulang kerja |
| `stress-1…6` | 3 req/s, ×1,5 per tahap (3; 4,5; 6,75; 10,1; 15,2; 22,8) | 2 menit per tahap | naik sampai kondisi berhenti |

Uji tekanan berhenti bila p95 > 60 s, error > 1 %, porsi rute *fallback* naik tajam dibanding *peak* (lebih dari 20
poin persentase atau lebih dari dua kali), atau 429 > 10 %.

## 3. Respons yang dihitung

Sesuai desain 5.5:
- **Waktu respons** mencakup 200, termasuk rute *fallback* (`route_source: baseline`), semua 5xx termasuk 503 dan
  504, serta *timeout* klien yang dihitung 70 s.
- **Dikeluarkan dari waktu respons:** 400, 422, dan 429, karena permintaan itu tidak sampai ke pemrosesan rute
  (validasi, tidak ada rute, atau dibatasi *rate limiter*).
- **Tingkat error (EDO-03)** = (5xx + *timeout* klien) / semua permintaan.

Semua 422 dalam uji ini bernilai `no_route_found`: pasangan set uji yang memang tidak punya rute pada moda `bike`,
misalnya `trained-range-test-00020` dan `-00030`. Jumlahnya 21 dari 682 (3,1 %) di fase *normal*. Ini masalah data
uji, bukan gangguan server.

## 4. Kontras *warm-up* (cold vs normal)

Kontras ini **tidak terukur** dalam uji ini, karena fase *cold* tidak dimulai dari layanan yang diam:
- pemeriksaan prasyarat berakhir sekitar 13.07 UTC, hanya ±5 menit sebelum uji;
- Cloud Monitoring mencatat 1 instance `cache-api` dan 1 instance `gateway` sepanjang 13.06–13.25 UTC;
- jadi fase *cold* berjalan pada instance yang sudah hangat. p95-nya 0,67 s, setara dengan fase *normal* di luar
  lonjakan error.

Uji berikutnya perlu didahului minimal 15–20 menit tanpa lalu lintas, hingga jumlah instance turun ke 0, agar *cold
start* (memuat graf dan model) terukur.

## 5. Fase *normal*: hasil dan penyebab error

Fase berjalan pukul 13.12.57–13.24.30 UTC dan dihentikan pukul 13.24.
- **Sumber angka.** Proses k6 menulis hasil per permintaan hanya di akhir fase, jadi hasil sisi klien untuk fase
  ini hilang saat dihentikan. Angkanya diambil dari access log gateway (`duration_s`, definisi EDO-02) dan Cloud
  Monitoring, disimpan di [`normal-server.json`](../../tests/load/results/20261201T131145Z/normal-server.json)
  oleh `normal_server.py`.
- **Di luar dua lonjakan,** layanan stabil: sekitar 58 respons 200 per menit dan p50 0,26 s.
- **Dua lonjakan error:**

| Lonjakan | 503 | Waktu respons 503 | Cloud SQL `statement_timeout` |
|---|---:|---|---|
| 13.17.01–13.17.31 UTC | 12 | 8,0–39,2 s | 13.16.38 dan 13.17.08 |
| 13.21.28–13.21.54 UTC | 16 | 12,6–37,9 s | 13.21.33 |

**Rantai penyebab, dari log dan metrik:**
1. **Gateway hanya meneruskan.** Ke-28 respons 503 sama dengan 503 dari `cache-api` pada saat yang sama (log
   permintaan Cloud Run kedua layanan).
2. **`cache-api` kehabisan koneksi basis data.** Ia mencatat tepat 28 kali `cache_unavailable: Basis data cache
   tidak tersedia (TimeoutError)`. Di `src/backend/osm/db.py`, pesan ini berarti `pool.acquire` melewati
   `connect_timeout_s` (5 s): semua koneksi pool (maksimal 10 per instance) sedang terpakai, atau basis data tidak
   terjangkau. Ini bukan kueri yang melewati batas waktu.
3. **Ada kueri lambat di Cloud SQL.** Pada waktu yang sama Cloud SQL membatalkan tiga kueri dari `cache-api`
   (`canceling statement due to statement timeout`), dan `cache-api` mencatat tiga `query_timeout` pada kueri
   `pollutant_sources`. Metrik Cloud SQL per menit (menit berakhir pada jam yang tertulis):

| Menit (UTC) | 13.15 | 13.16 | 13.17 | **13.18** | 13.19 | 13.20 | 13.21 | **13.22** | 13.23 | 13.24 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CPU Cloud SQL | 0,17 | 0,17 | 0,44 | **0,64** | 0,37 | 0,16 | 0,27 | **0,50** | 0,41 | 0,18 |
| Bacaan disk (op/s) | 42 | 24 | **427** | 26 | 0,4 | 0,2 | 5 | 9 | 0 | 0 |
| Koneksi (backends) | 5 | 5 | **16** | 12 | 12 | 12 | 12 | 12 | 12 | 12 |
| CPU p99 `cache-api` | 0,07 | 0,07 | 0,08 | **0,50** | 0,20 | 0,08 | 0,08 | **0,40** | 0,36 | 0,07 |

4. **Bukan karena kapasitas Cloud Run.** Jumlah instance `cache-api` dan `gateway` tetap 1 sepanjang uji; Cloud
   Run tidak menambah instance, dan CPU `cache-api` di bawah 50 %.

**Komponen yang pertama menurun: Cloud SQL `sippolusi-db` (`db-g1-small`).** Gejalanya di 1 req/s: kueri yang
lambat (bacaan disk tinggi, `statement_timeout`) menahan koneksi pool `cache-api`, sehingga permintaan lain gagal
mendapat koneksi dalam 5 s dan dijawab 503. **Dugaan yang belum dibuktikan**, perlu dicek pemilik `cache-api` dan
basis data:
- beberapa pasangan asal–tujuan memicu kueri yang membaca area graf atau polusi yang tidak ada di *buffer cache*
  `db-g1-small` (RAM kecil), sehingga kueri harus membaca disk;
- kueri `pollutant_sources` sendiri lambat.

Lonjakan kedua (13.21) terjadi sekitar 4,5 menit (±270 permintaan) setelah yang pertama. Satu putaran set uji
adalah 250 pasangan, jadi pasangan tertentu bisa jadi pemicunya, tetapi ini belum dipastikan. Log `cache-api` tidak mencatat pasangan
asal–tujuan, dan hasil k6 per permintaan untuk fase ini hilang.

## 6. Waktu klien vs waktu gateway

Waktu klien mencakup jaringan dari laptop penguji ke Cloud Run. `duration_s` di log gateway diukur sejak permintaan
diterima gateway, sesuai definisi EDO-02. Untuk fase *cold*, yang hasil kliennya utuh:

| Fase | Klien p50 / p95 / maks | Gateway p50 / p95 / maks | Selisih p95 |
|---|---|---|---:|
| cold | 0,31 / 0,67 / 0,83 s | 0,25 / 0,62 / 0,78 s | ±0,05 s |

Jaringan menambah sekitar 50–60 ms per permintaan, jauh di bawah ambang 60 s. Kesimpulan EDO-02 dari sisi klien dan
sisi gateway akan sama. Untuk fase *normal* hanya angka gateway yang tersedia (bagian 5).

## 7. Uji tekanan

**Tidak dijalankan.** Sistem sudah melewati batas EDO-03 pada beban normal, dan uji tekanan pada produksi hanya akan
memperberat gangguan yang sama bagi pengguna. Dari data yang ada:
- **kapasitas sehat maksimum belum dapat dinyatakan.** Yang diketahui hanyalah bahwa 1 req/s sudah memicu error di
  atas 1 %;
- **komponen yang pertama menurun adalah Cloud SQL** (bagian 5), bukan `cache-api` atau `gateway`.

## 8. Status definition of done #111

| Butir | Status |
|---|---|
| Skenario, konfigurasi, dan environment | terdokumentasi (bagian 1) |
| Laju request dan jumlah profil beban | terdokumentasi (bagian 2); hanya *cold* dan sebagian *normal* yang dijalankan |
| Pemanasan atau kontras *warm-up* | **belum**: fase *cold* berjalan pada instance hangat (bagian 4) |
| p95 dan tingkat error terhadap target desain | *normal*: p95 28,7 s lulus EDO-02, error 4,1 % **gagal** EDO-03, dengan kurang dari 1.000 permintaan; *peak* belum diuji |
| Respons yang dihitung | terdokumentasi (bagian 3) |
| Uji tekanan bertahap sampai ada komponen yang menurun | **belum dijalankan**; komponen yang menurun sudah terlihat di beban normal (Cloud SQL) |

Issue #111 **belum dapat ditutup** dengan uji ini.

## 9. Keterbatasan

- Satu sumber beban (satu laptop, satu jaringan). Klien yang berbeda hanya disimulasikan lewat token dan alamat
  sintetis.
- Satu kali uji, dihentikan lebih awal: kurang dari 1.000 permintaan di fase *normal*, tanpa *peak* dan *stress*.
- Lingkungan produksi: pengguna nyata, kalau ada, ikut terdampak dan bisa ikut tercatat di log gateway. Tidak ada
  lalu lintas pengguna yang terlihat selama uji: log permintaan gateway 13.11–13.24 UTC hanya berisi 745 permintaan
  k6 ke `/v1/routes` dan 13 probe Blackbox ke `/gateway-health`.
- Hasil k6 per permintaan fase *normal* hilang; angka fase itu dari log gateway, yang tidak mencatat *timeout* sisi
  klien. Tidak ada respons yang mendekati 70 s; yang terlama 39,6 s.
- Data Worker dijeda selama uji (bagian 1). Dalam operasi normal, beban Data Worker pada Cloud SQL di menit :15–:30
  bisa memperburuk gejala di bagian 5.
- Penyebab kueri lambat di Cloud SQL belum dipastikan (dugaan di bagian 5).

## 10. Langkah berikutnya

1. **Pemilik `cache-api` dan basis data menyelidiki kueri yang kena `statement_timeout`** pada 13.16.38, 13.17.08,
   dan 13.21.33 UTC, misalnya lewat Query Insights Cloud SQL, beserta apakah pool 10 koneksi dengan acquire 5 s
   sesuai untuk `db-g1-small`.
2. **Supaya penyebabnya bisa dilacak,** pasangan asal–tujuan, atau `od_id` dari k6 lewat header, sebaiknya bisa
   ditautkan ke `request_id` di log `cache-api`.
3. **Setelah perbaikan, uji diulang penuh:**
   - didahului minimal 15–20 menit tanpa lalu lintas, untuk kontras *cold start*;
   - dimulai setelah menit :30 tanpa menjeda Data Worker;
   ```bash
   PROXY_TOKEN="$(gcloud secrets versions access latest --secret=gateway-proxy-token --project=sippolusi)" python3 tests/load/run_load.py run
   ```
4. **`run_load.py` sebaiknya menulis hasil k6 per permintaan secara bertahap** (misalnya `--out json` ke berkas),
   agar hasil tidak hilang bila uji dihentikan di tengah fase.

## Reproduksi laporan ini

```bash
python3 tests/load/run_load.py analyze tests/load/results/20261201T131145Z
```
```bash
python3 tests/load/results/20261201T131145Z/normal_server.py tests/load/results/20261201T131145Z/normal-server.json
```

Perintah kedua membaca Cloud Logging dan Cloud Monitoring, yang menyimpan log 30 hari dan metrik 6 minggu. Akses
yang dibutuhkan: baca Logging dan Monitoring di proyek `sippolusi`.
