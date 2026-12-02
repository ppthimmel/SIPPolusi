# Uji beban dan uji tekanan `POST /v1/routes` (issue #111) — laporan versi 2, 2 Desember 2026

| Versi | Tanggal uji | Versi sistem | Hasil singkat | Laporan |
|---|---|---|---|---|
| 1 | 1 Desember 2026, 13.11–13.24 UTC | `5f25053`, Cloud SQL `db-g1-small` | dihentikan di fase *normal*: 4,1 % 503 (Cloud SQL) | [`load-stress-test-111.md`](load-stress-test-111.md) |
| **2** | **2 Desember 2026, 03.30–04.07 UTC** | **`3bfc438` (PR #135), Cloud SQL `db-custom-1-3840`** | ***normal* lulus; sistem menjawab paling banyak ±7,5–8,5 req/s** | dokumen ini |

Laporan versi 1 tidak diubah. Versi ini mengulang uji yang sama dengan profil yang diperbarui (bagian 2) setelah
perbaikan dari versi 1 di-deploy. Alat uji: [`tests/load/`](../../tests/load/README.md). Hasil mentah:
[`tests/load/results/20261202T033013Z/`](../../tests/load/results/20261202T033013Z).

Laporan ini sudah direvisi setelah review PR #134: angka kapasitas, throughput, dan jumlah 429, serta klaim "tanpa
error", dikoreksi. Rinciannya ada di [Riwayat revisi](#riwayat-revisi).

**Ringkasan.**
- **Beban normal lulus.** Fase *normal* (1 req/s, 10 menit) lulus EDO-02 dan EDO-03: p95 **1,44 s**, error **0 %**.
  Di versi 1, fase yang sama gagal dengan 4,1 % 503.
- **Sistem menjawab paling banyak ±7,5–8,5 permintaan per detik.** Beban puncak dinaikkan dari 2 req/s (×1,5 setiap
  2 menit). Uji berhenti di *peak-6* (15,2 req/s) karena **34,9 % permintaan ditolak 429** oleh Cloud Run, di atas
  batas berhenti 10 %. Penilaian tahap per tahap:
  - **Menurut aturan berhenti skrip,** tahap terakhir yang lolos adalah *peak-5* (10,1 req/s). Tetapi di tahap itu
    ±9,8 permintaan datang per detik sementara hanya 7,5–7,7 yang terjawab, sehingga antrean tumbuh lalu tertahan
    di ±210. Tahap 2 menit terlalu pendek untuk membuat waktu tunggu melewati 60 s. Jadi 10,1 req/s **bukan**
    kapasitas yang bisa dipertahankan.
  - **Di *peak-4*** (nominal 6,75 req/s) hanya ±6,3 req/s yang benar-benar terkirim (754 dari 810). Antreannya
    menyusut menjelang akhir tahap (158 → 129 → 70) tetapi belum habis, dan 8 permintaan ditolak 429. Laju ini
    **belum terbukti** bisa dipertahankan (bagian 7).
  - **Bila penolakan 429 dihitung sebagai kegagalan,** tahap terakhir yang lulus EDO-03 adalah *peak-3* (4,5 req/s)
    (bagian 5).
- **Tidak ada 5xx atau *timeout*.** Rute *fallback* juga tidak ada. Namun mulai *peak-4* sebanyak 688 permintaan
  (8 + 46 + 634) ditolak 429 oleh Cloud Run karena server penuh, dan penolakan ini adalah kegagalan dari sisi pengguna.
- **Komponen yang pertama menurun adalah `cache-api`** saat menghitung rute (bagian 7):
  - throughput rute sukses mentok di ±7,5–8,5 rute/s;
  - CPU tertahan di sekitar satu dari dua vCPU per instance;
  - antrean yang ditimbulkannya membuat `gateway` di Cloud Run kehabisan slot konkurensi dan menolak permintaan
    dengan 429.

  Cloud SQL tidak lagi menjadi hambatan: CPU-nya ≤ 0,30.

| Fase | Laju | Permintaan | Status | p50 | p95 | Maks | Error (5xx + timeout) | 429 | EDO-02 (p95 < 60 s) | EDO-03 (error < 1 %) |
|---|---:|---:|---|---:|---:|---:|---:|---:|---|---|
| cold | 1 req/s, 1 menit | 61 | 59× 200, 2× 422 | 0,18 s | 4,79 s | 6,95 s | 0 % | 0 | — | — |
| **normal** | 1 req/s, 10 menit | 601 | 583× 200, 18× 422 | 0,15 s | **1,44 s** | 2,63 s | **0 %** | 0 | **lulus** | **lulus** |
| peak-1 | 2 req/s | 240 | 233× 200, 7× 422 | 0,16 s | 15,64 s | 22,42 s | 0 % | 0 | lulus | lulus |
| peak-2 | 3 req/s | 341 | 331× 200, 10× 422 | 0,20 s | 29,07 s | 33,61 s | 0 % | 0 | lulus | lulus |
| peak-3 | 4,5 req/s | 503 | 489× 200, 14× 422 | 2,08 s | 35,29 s | 38,82 s | 0 % | 0 | lulus | lulus |
| peak-4 | 6,75 req/s | 754 | 726× 200, 20× 422, 8× 429 | 17,56 s | 38,62 s | 41,14 s | 0 % | 1,1 % | lulus | lulus |
| peak-5 | 10,1 req/s | 1.172 | 1.091× 200, 35× 422, 46× 429 | 17,98 s | 34,84 s | 40,79 s | 0 % | 3,9 % | lulus | lulus |
| peak-6 | 15,2 req/s | 1.814 | 1.148× 200, 32× 422, 634× 429 | 19,74 s | 36,91 s | 39,61 s | 0 % | **34,9 %** | — | — (berhenti: 429 > 10 %) |

Waktu di tabel diukur di klien. Kolom "EDO-03" mengikuti definisi desain (5xx + *timeout*); penilaian bila 429
dihitung sebagai kegagalan ada di bagian 5. Percobaan pertama *peak-3* terhenti karena artefak alat uji, lalu diulang;
tabel memuat hasil ulangannya (bagian 5.1).

## 1. Skenario, konfigurasi, dan environment

**Yang berubah sejak versi 1:**
- **Kode.** Gateway, frontend, dan `cache-api` menjalankan `3bfc438`, merge PR #135 (graf dan bobot rute dibaca
  dari memori `cache-api`, plus pembatas jalur cadangan basis data). Deploy selesai 03.15 UTC; image ketiganya
  bertag `3bfc43831c2045dc4aea6473aa0104df9884000f`.
- **Basis data.** Cloud SQL dinaikkan dari `db-g1-small` ke `db-custom-1-3840` langsung di GCP pada 2 Desember
  (dicatat di `CHANGELOG.md` PR #135).
- **Profil uji.** Diubah atas permintaan penguji (bagian 2).

Karena kode dan basis data berubah bersamaan, perbaikan dari versi 1 tidak bisa diatribusikan ke salah satunya saja
(bagian 9).

| Komponen | Ukuran saat uji | Revisi |
|---|---|---|
| `gateway` (NGINX, Cloud Run) | 1 vCPU / 256 MiB, 0–2 instance, konkurensi 80 per instance | `gateway-00023-jct` |
| `cache-api` (backend rute, Cloud Run) | 2 vCPU / 4 GiB, 0–2 instance, konkurensi 160 per instance, `cpu-throttling: false` | `cache-api-00028-5jj` |
| Cloud SQL `sippolusi-db` (PostgreSQL) | `db-custom-1-3840` (1 vCPU, 3,75 GB) | — |
| Penyedia rute | weighted A\* (`weighted:weighted-astar-1`) | tercatat di setiap respons 200 |
| Graf / window polusi | `jakarta-20261005` / window 02.00 UTC, selesai ditulis 03.24 UTC | — |

**Beban.** Sama dengan versi 1:
- k6 `grafana/k6:2.4.0` di Docker, dari satu laptop penguji lewat internet publik;
- laju kedatangan konstan (model terbuka);
- 250 pasangan set uji EAI-04, bergiliran dengan urutan yang sama;
- moda `bike`, alpha bergilir 0–1;
- setiap permintaan menjadi klien tersendiri lewat `gateway-proxy-token` dan `X-Sippolusi-Client-IP` dari
  198.18.0.0/15.

**Waktu uji.** Uji dimulai 03.30.13 UTC, setelah siklus Data Worker 03.15, dan selesai 04.06 UTC, sebelum siklus
04.15. Data Worker **tidak dijeda**; konfigurasi GCP tidak diubah.

**Prasyarat** diperiksa **setelah** uji, pukul 03.51–03.54 UTC, supaya layanan tetap diam sebelum fase *cold*
(lihat versi 1, bagian 4):

| Cek | Hasil |
|---|---|
| CI dan deploy `3bfc438` | sukses, job `deploy / gcp / deploy / cloud run` selesai 03.15.10 UTC |
| 15 POST serentak tanpa header khusus | 6× 200, 9× 429 |
| 15 POST serentak dengan `X-Real-IP` palsu yang berbeda | 6× 200, 9× 429 (tetap dibatasi) |
| `run_load.py smoke` | 3× 200, p95 0,17 s, solver `weighted` |

## 2. Laju dan profil beban

Profil diubah dari versi 1 atas permintaan penguji: *cold* 1 menit, *normal* 10 menit, lalu beban puncak dinaikkan
sampai sistem gagal.

| Fase | Laju | Durasi | Tujuan |
|---|---|---|---|
| `cold` | 1 req/s | 1 menit | langsung setelah layanan diam: kontras *warm-up* |
| `normal` | 1 req/s (3.600 rute/jam) | 10 menit | beban harian yang wajar untuk satu kota |
| `peak-1…8` | mulai 2 req/s (7.200 rute/jam), ×1,5 setiap 2 menit: 2; 3; 4,5; 6,75; 10,1; 15,2; 22,8; 34,2 | 2 menit per tahap | beban puncak, dinaikkan sampai kondisi berhenti |

Laju 1 dan 2 req/s tetap **asumsi**, karena Dokumen Desain tidak menetapkan angka. Kondisi berhenti sama dengan
versi 1, tetapi pembandingnya kini fase *normal*: p95 > 60 s, error > 1 %, porsi *fallback* naik tajam, atau
429 > 10 %.

**Penyimpangan dari desain 5.5:**
- **Fase *normal* hanya 601 permintaan**, di bawah syarat ≥ 1.000, karena durasinya dibatasi 10 menit.
- **Beban puncak tidak diuji sebagai satu profil ≥ 1.000 permintaan**, melainkan sebagai tahap naik. *peak-1*
  (2 req/s) hanya 240 permintaan.
- **Laju yang tercapai lebih rendah dari rencana mulai *peak-2*.** k6 hanya memulai `RATE × 20` VU di awal tahap,
  dan menambah VU di tengah tahap terlalu lambat, sehingga sebagian iterasi tidak sempat dijalankan ketika banyak
  permintaan sedang menunggu. Permintaan yang tidak terkirim ini membuat hasil tampak sedikit lebih baik daripada
  seharusnya:

| Tahap | Rencana | Terkirim |
|---|---:|---:|
| peak-2 | 360 | 341 |
| peak-3 | 540 | 503 |
| peak-4 | 810 | 754 |
| peak-5 | 1.214 | 1.172 |
| peak-6 | 1.822 | 1.814 |

## 3. Respons yang dihitung

Sama dengan versi 1, bagian 3:
- **Waktu respons** mencakup 200 (termasuk *fallback*), 5xx, dan *timeout* klien (dihitung 70 s).
- **Dikeluarkan:** 400, 422, dan 429.
- **Tingkat error** = (5xx + *timeout*) / semua permintaan.

Semua 422 bernilai `no_route_found` (pasangan set uji tanpa rute, misalnya `trained-range-test-00020`).

**Catatan tentang 429.** Log permintaan Cloud Run untuk 03.29–04.08 UTC berisi 708 respons 429 dari layanan
`gateway`, dari dua sumber:
- **690 dari Cloud Run sendiri, semuanya di dalam tahap uji** (636 di *peak-6*, 46 di *peak-5*, 8 di *peak-4*),
  dengan pesan "The request was aborted after waiting too long for an available instance". Respons ini tidak pernah
  sampai ke NGINX, jadi tidak tercatat di log akses gateway. k6 menerima 688 di antaranya (634 + 46 + 8).
- **18 dari *rate limiter* gateway saat cek prasyarat** setelah uji: 9 pukul 03.51.30 dan 9 pukul 03.52.36 UTC,
  dikirim `Python-urllib` dari mesin penguji. Keduanya bukan bagian uji beban.

Mengikuti aturan desain, 429 dikeluarkan dari waktu respons dan tingkat error. Penolakan karena server penuh sangat
berbeda dari penolakan *rate limiter*, jadi bagian 5 juga memberi penilaian bila 429 ini dihitung sebagai kegagalan.
Porsi 429 juga dipakai sebagai kondisi berhenti.

## 4. Kontras *warm-up* (cold vs normal)

Kali ini *cold start* terukur: `cache-api` diam sejak deploy 03.15 UTC dan dimulai ulang oleh permintaan pertama.
Urutannya di log `cache-api`:

| Waktu (UTC) | Kejadian |
|---|---|
| 03.30.15 | instance baru dimulai (`AUTOSCALING`) |
| 03.30.17 | aplikasi siap menerima permintaan |
| 03.30.29 | graf kota `jakarta-20261005` termuat ke memori dalam 12,5 s (RSS proses 709 MB) |
| 03.30.33 | bobot window termuat; sejak itu rute dibaca dari memori |

| Fase | p50 | p95 | Maks | Catatan |
|---|---:|---:|---:|---|
| cold | 0,18 s | 4,79 s | 6,95 s | ±20 s pertama dilayani lewat basis data; permintaan pertama 1,3–4,8 s |
| normal | 0,15 s | 1,44 s | 2,63 s | semua dari memori |
| normal, hanya pasangan `trained-range` | 0,14 s | 0,42 s | 0,76 s | sebanding dengan *cold* |

**Perbandingan ini tidak setara.** Fase *cold* hanya berisi pasangan `trained-range` (61 permintaan pertama urutan
file), sedangkan *normal* berisi 100 pasangan `longer-trips` (3–8 km) dari 601. Pada kelompok pasangan yang sama, p95
*normal* adalah 0,42 s, jadi efek *warm-up* justru lebih besar daripada yang tampak di baris kedua. Alat uji kini
mengacak urutan pasangan, sehingga semua fase berisi campuran yang serupa.

Selama pemanasan tidak ada `route_busy` maupun `cache_unavailable`: pembatas jalur cadangan dari PR #135 tidak
sampai menolak permintaan.

Saat instance `cache-api` kedua dimulai di tengah *peak-4* (03.57.53 UTC), graf termuat dalam 15,4 s (RSS 734 MB),
juga tanpa `route_busy`. Memori `cache-api` maksimal 28 % dari 4 GiB.

## 5. Hasil per profil terhadap EDO-02 dan EDO-03

EDO-03 dinilai dua cara:
- **Definisi desain:** 5xx + *timeout*, dibagi semua permintaan. 429 dikeluarkan.
- **429 dihitung sebagai kegagalan:** (5xx + *timeout* + 429 dari Cloud Run), dibagi semua permintaan.

| Tahap | Laju | p95 | 5xx + *timeout* | + 429 Cloud Run | EDO-02 | EDO-03, definisi desain | EDO-03, 429 dihitung |
|---|---:|---:|---:|---:|---|---|---|
| normal | 1 req/s | 1,44 s | 0 % | 0 % | **lulus** | **lulus** | **lulus** |
| peak-1 | 2 req/s | 15,64 s | 0 % | 0 % | lulus | lulus | lulus |
| peak-2 | 3 req/s | 29,07 s | 0 % | 0 % | lulus | lulus | lulus |
| peak-3 | 4,5 req/s | 35,29 s | 0 % | 0 % | lulus | lulus | lulus |
| peak-4 | 6,75 req/s | 38,62 s | 0 % | 1,06 % | lulus | lulus | **gagal** |
| peak-5 | 10,1 req/s | 34,84 s | 0 % | 3,9 % | lulus | lulus | **gagal** |
| peak-6 | 15,2 req/s | 36,91 s | 0 % | 34,9 % | lulus | lulus | **gagal** (uji berhenti) |

Menurut definisi desain, ambang lulus di semua tahap. Bila penolakan karena server penuh dihitung sebagai kegagalan,
tahap terakhir yang lulus adalah *peak-3* (4,5 req/s). p95 di *peak-4* sampai *peak-6* juga tidak mencakup permintaan
yang ditolak.

Terlepas dari ambang, **pengalaman pengguna sudah menurun sejak 2 req/s**:
- **Mulai 2 req/s, p95 15–39 s.** Pasangan `longer-trips-test-*` (3–8 km) datang berurutan dalam set uji, sehingga
  rute jauh menumpuk dan waktu tunggunya terus naik selama blok itu, misalnya dari 4 s ke 17 s di *peak-1*.
- **Mulai *peak-4* (nominal 6,75 req/s), p50 sekitar 18 s.** Separuh permintaan menunggu sekitar 18 s, termasuk rute pendek.

### 5.1 Percobaan pertama *peak-3* (artefak alat uji)

Percobaan pertama *peak-3* (03.46.11–03.48.42 UTC) dihentikan oleh `run_load.py` dengan "error rate 2,29 % > 1 %".
Penyebabnya alat uji, bukan sistem:
- **Yang terjadi.** Ke-11 "timeout" (`transport:1050`) semuanya terjadi pukul 03.48.42, tepat saat tahap berakhir,
  dengan durasi 30–37 s, bukan 70 s. Itu permintaan yang masih berjalan lalu diputus k6 setelah *graceful stop*
  bawaan 30 s.
- **Bukti dari log gateway.** Untuk rentang yang sama, gateway mencatat 504 permintaan: 490× 200 dan 14× 422, tanpa
  5xx, maksimum 38,9 s ([`server-evidence.json`](../../tests/load/results/20261202T033013Z/server-evidence.json),
  `cut_peak_3_at_gateway`).
- **Perbaikan.** `gracefulStop` di `route_load.js` diperpanjang menjadi 75 s, lebih lama dari *timeout* 70 s.
- **Pengulangan.** Tahap *peak* dilanjutkan mulai *peak-3* pukul 03.54.14 UTC dengan
  [`continue_peak.py`](../../tests/load/results/20261202T033013Z/continue_peak.py). Hasilnya cocok dengan log
  gateway percobaan pertama: p95 35,3 s, 0 % error.
- **Yang disimpan.** Hasil percobaan pertama disimpan sebagai `cut-peak-3.*` dan tidak dipakai dalam penilaian.
- **Efek jeda.** Di antara kedua percobaan ada jeda ±7,5 menit untuk cek prasyarat. Layanan tetap hangat, dengan 2
  instance `gateway` dan 1 instance `cache-api`.

## 6. Waktu klien vs waktu gateway

| Fase | Klien p50 / p95 | Gateway p50 / p95 / maks (`duration_s`) |
|---|---|---|
| cold | 0,18 / 4,79 s | 0,12 / 4,73 / 6,85 s |
| normal | 0,16 / 1,44 s | 0,09 / 1,34 / 2,57 s |
| peak-1 | 0,16 / 15,64 s | 0,09 / 15,58 / 22,36 s |
| peak-2 | 0,20 / 29,07 s | 0,13 / 29,03 / 33,55 s |
| peak-3 | 2,08 / 35,29 s | 2,02 / 35,22 / 38,65 s |
| peak-4 | 17,56 / 38,62 s | 16,87 / 38,55 / 40,79 s |
| peak-5 | 17,98 / 34,84 s | 16,28 / 30,44 / 35,06 s |
| peak-6 | 19,74 / 36,91 s | 18,15 / 30,47 / 32,61 s |

- **Sampai *peak-4*,** selisih klien dan gateway hanya 0,05–0,1 s, yaitu jaringan dari laptop penguji.
- **Di *peak-5* dan *peak-6*,** p95 klien 4–6 s lebih tinggi dari gateway. Selisih itu adalah waktu menunggu instance
  di antrean Cloud Run sebelum permintaan sampai ke NGINX, yang tidak terlihat di `duration_s`.
- **EDO-02 diukur sejak permintaan diterima gateway,** jadi angka gateway sesuai definisinya. Kesimpulan lulus/gagal
  sama di kedua sisi.

## 7. Uji tekanan: kapasitas dan komponen yang pertama menurun

**Kapasitas.** Uji berhenti di *peak-6* (15,2 req/s) karena 34,9 % permintaan ditolak 429. Menurut aturan skrip,
kapasitas maksimum adalah tahap terakhir tanpa alasan berhenti, yaitu *peak-5* (10,1 req/s; `max_capacity_rps` di
`report.json`). Data per permintaan menunjukkan angka itu terlalu tinggi:

| Tahap | Laju datang (120 s pertama) | Rute 200 per detik (selama tahap berlangsung) | Masih menunggu pada detik 30 / 60 / 90 / 119 |
|---|---:|---:|---|
| peak-3 | 4,2 /s | 3,2 /s (152 s) | 1 / 64 / 100 / 45 |
| peak-4 | 6,3 /s | 5,2 /s (140 s) | 3 / 158 / 129 / 70 |
| peak-5 | 9,8 /s | 7,6 /s (144 s) | 97 / 185 / 210 / 208 |
| peak-6 | 15,1 /s | 8,0 /s (144 s) | 242 / 290 / 203 / 160 |

- **Di *peak-5*, antrean tumbuh lalu tertahan di ±210.** Permintaan datang ±9,8 per detik tetapi rute sukses hanya
  7,5–7,7 per detik; antrean naik dari 97 ke 185 lalu bertahan di ±210 sampai akhir tahap. Tahap 2 menit terlalu pendek untuk membuat waktu tunggu melewati
  60 s; dengan tahap lebih panjang, *peak-5* kemungkinan gagal EDO-02.
- **Di *peak-6*, antrean tidak tumbuh lagi** karena Cloud Run mulai menolak 34,9 % permintaan.
- **Batas atas jawaban sistem: ±7,5–8,5 rute per detik.**
- ***peak-4* (nominal 6,75 req/s): ±6,3 req/s terkirim** (754 dari 810) dalam tahap 2 menit. Antreannya menyusut
  menjelang akhir (158 → 129 → 70) tetapi belum habis, dan 8 permintaan ditolak 429. Ini laju tertinggi yang
  antreannya mulai surut, tetapi **belum terbukti** bisa dipertahankan lebih lama dari 2 menit.
- **Bila 429 dihitung sebagai kegagalan:** *peak-3*, 4,5 req/s (bagian 5).

Kolom "Masih menunggu" dihitung dari `*.jsonl.gz`: waktu kirim adalah `t − ms`, dan permintaan dihitung menunggu bila
sudah dikirim tetapi belum selesai pada detik itu.

**Komponen yang pertama menurun: `cache-api` saat menghitung rute.** Kegagalan yang terlihat (429) terjadi di
`gateway`, tetapi itu akibat, bukan penyebab. Metrik per menit di
[`server-evidence.json`](../../tests/load/results/20261202T033013Z/server-evidence.json):

| | normal | peak-1–2 | peak-3 | peak-4 | peak-5 | peak-6 |
|---|---:|---:|---:|---:|---:|---:|
| Instance `cache-api` | 1 | 1 | 1 | 1 → 2 | 2 | 2 |
| CPU p99 `cache-api` (dari 2 vCPU) | ≤ 0,30 | ≤ 0,28 | ≤ 0,47 | 0,30–0,51 | 0,43–0,51 | 0,38–0,52 |
| Instance `gateway` | 1 | 1 | 2 | 2 | 2 | 2 |
| CPU p99 `gateway` | 0,01 | 0,01 | 0,02 | 0,02 | 0,02 | 0,02 |
| CPU Cloud SQL | ≤ 0,23 | 0,10–0,11 | 0,10 | 0,11–0,30 | 0,11–0,30 | 0,11 |
| Koneksi Cloud SQL | ≤ 13 | 4–12 | 8–12 | 12–22 | 22 | 22 |
| Rute 200 per detik, selama tahap berlangsung | 0,97 | 1,75–2,76 | 3,21 | 5,17 | 7,56 | 8,00 |

**Rantainya:**
1. **Throughput `cache-api` mentok.** Rute sukses naik sampai ±7,5–8,5 per detik, lalu tidak naik lagi meskipun laju
   permintaan naik 1,5×: *peak-5* 7,6/s, *peak-6* 8,0/s. Dengan 2 instance, CPU p99 `cache-api` tertahan di sekitar
   **0,5 dari 2 vCPU**, kira-kira satu inti per instance. **Dugaan yang belum dibuktikan dengan profiling:**
   perhitungan rute A\* di Python terikat GIL, sehingga satu instance tidak bisa memakai kedua vCPU-nya.
2. **Rute jauh paling terasa.** Pasangan `longer-trips-test-*` datang berurutan dan masing-masing butuh beberapa
   detik, sehingga mulai 2 req/s waktu tunggunya menumpuk sampai 15–40 s.
3. **Penskalaan terlambat.** `cache-api` baru menambah instance kedua pukul 03.57.53 (*peak-4*). Sebelumnya p95 sudah
   15–35 s di satu instance. **Dugaan:** autoscaler Cloud Run memakai target CPU sekitar 60 %, padahal proses yang
   terikat satu inti tidak pernah melewati ±50 % dari 2 vCPU. Instance kedua baru ditambah karena konkurensi.
4. **`gateway` kehabisan slot.** Kapasitasnya 2 instance × konkurensi 80 = 160 permintaan sekaligus. Menurut hukum
   Little, 15 req/s × ±20 s waktu tunggu ≈ 300 permintaan sekaligus. Begitu slot penuh, Cloud Run menolak dengan 429.
   CPU `gateway` tetap ±0,02, jadi NGINX sendiri tidak sibuk.
5. **Bukan basis data.** CPU Cloud SQL ≤ 0,30 dan tidak ada `statement_timeout`, `cache_unavailable`, atau
   `route_busy`.

## 8. Perbandingan dengan versi 1

| | Versi 1 (1 Desember) | Versi 2 (2 Desember) |
|---|---|---|
| Fase *normal* (1 req/s) | 682 permintaan, p95 28,7 s, **error 4,1 %**: gagal EDO-03 | 601 permintaan, p95 1,44 s, **error 0 %**: lulus |
| Rute jauh di 1 req/s | menghabiskan pool koneksi Cloud SQL, 503 | dari memori, tanpa error |
| *cold* | tidak terukur (layanan hangat) | p95 4,79 s, pemuatan memori 12,5 s + ±4 s |
| Beban puncak / tekanan | tidak dijalankan | sampai 15,2 req/s; menjawab paling banyak ±7,5–8,5 req/s; di ±6,3 req/s terkirim antrean mulai surut, belum terbukti bertahan |
| Komponen pertama menurun | Cloud SQL (kueri lambat, pool habis) | `cache-api` (perhitungan rute, ±1 inti per instance) |
| 429 | hanya dari *rate limiter* (cek prasyarat) | dari Cloud Run saat `gateway` penuh, mulai *peak-4* |

## 9. Status definition of done #111

| Butir | Status |
|---|---|
| Skenario, konfigurasi, dan environment | terdokumentasi (bagian 1) |
| Laju request dan jumlah profil beban | terdokumentasi (bagian 2); 3 profil: *cold*, *normal*, *peak* bertahap |
| Pemanasan atau kontras *warm-up* | terukur: *cold* p95 4,79 s vs *normal* 1,44 s (bagian 4) |
| p95 dan tingkat error terhadap target desain | *normal* lulus EDO-02 dan EDO-03. Bila 429 dihitung sebagai kegagalan, tahap terakhir yang lulus adalah 4,5 req/s; menurut definisi desain, semua tahap lulus (bagian 5). *normal* < 1.000 permintaan (bagian 2). |
| Respons yang dihitung | terdokumentasi (bagian 3), termasuk asal 429 |
| Uji tekanan bertahap sampai ada komponen yang menurun | sistem menjawab paling banyak ±7,5–8,5 req/s; di ±6,3 req/s terkirim (*peak-4*) antrean mulai surut tetapi belum terbukti bertahan. `cache-api` pertama menurun, terlihat sebagai 429 di `gateway` (bagian 7). |

Semua butir terpenuhi, dengan catatan penyimpangan jumlah permintaan di bagian 2.

## 10. Keterbatasan

- **Uji dan lingkungan.**
  - Satu sumber beban, klien sintetis lewat token, dan satu kali uji.
  - Lingkungan produksi: pengguna nyata ikut terdampak. Log gateway hanya memuat permintaan k6 dan probe Blackbox.
- **Dua perubahan diuji sekaligus.** PR #135 dan kenaikan tier Cloud SQL berlaku bersamaan, jadi perbaikan dari
  versi 1 tidak bisa dipisahkan di antara keduanya.
- **Jumlah permintaan.**
  - *normal* hanya 601 permintaan dan *peak-1* 240, di bawah 1.000 yang diminta desain.
  - Laju yang tercapai 3–7 % di bawah rencana pada *peak-2* sampai *peak-5* (bagian 2).
  - k6 tidak menyimpan jumlah iterasi yang dijatuhkan (`dropped_iterations`). Alat uji kini memulai semua VU sebelum
    tahap dan menyimpan jumlah itu di file meta.
- **Urutan pasangan uji adalah kasus terburuk.** Rute jauh datang berurutan dalam blok; lalu lintas nyata yang lebih
  tercampur kemungkinan memberi p95 lebih rendah di laju yang sama.
- **Satu alpha per pasangan.** Alpha berulang setiap 5 permintaan dan daftar pasangan setiap 250, sehingga setiap
  pasangan selalu mendapat alpha yang sama: hanya 250 dari 1.250 kombinasi yang diuji. Alat uji kini menggeser alpha
  setiap putaran.
- **Tahap 2 menit terlalu pendek** untuk menunjukkan kapasitas yang bisa dipertahankan: antrean *peak-5* tumbuh lalu
  tertahan di ±210 sampai tahap berakhir, dan antrean *peak-4* belum habis (bagian 7).
- ***peak-3* diulang setelah jeda.** Pengulangan dari *peak-3* berjalan setelah jeda ±7,5 menit (bagian 5.1), bukan
  langsung setelah *peak-2*.
- **Penyebab di `cache-api` masih dugaan.** Penyebab throughput `cache-api` (GIL) dan penskalaan yang terlambat belum
  dibuktikan dengan profiling.

## 11. Rekomendasi

1. **Profiling perhitungan rute di `cache-api`**, terutama rute 3–8 km. Jika memang terikat GIL, ada tiga opsi:
   - lebih dari satu proses worker per instance, misalnya `uvicorn --workers 2`, agar kedua vCPU terpakai;
   - instance yang lebih kecil tapi lebih banyak;
   - solver yang melepas GIL.
2. **Penskalaan `cache-api`.** Tinjau `max-instances` (sekarang 2) dan target konkurensi atau CPU-nya agar instance
   tambahan datang sebelum antrean terbentuk. Ini perubahan konfigurasi GCP dan perlu persetujuan pemilik layanan.
3. **Konkurensi `gateway`.** Selaraskan konkurensi `gateway` (80 × 2) dengan kapasitas `cache-api`. Menolak lebih
   awal dengan pesan yang jelas lebih baik daripada permintaan menunggu 18–40 s.
4. **Urutan pasangan sudah diacak** di `route_load.js` (bawaan sejak revisi ini). Uji berikutnya sebaiknya
   melaporkan juga urutan file (`PAIR_ORDER=file`) agar bisa dibandingkan dengan versi 1 dan 2.
5. **Uji ulang dengan *normal* ≥ 1.000 permintaan** (≥ 17 menit) bila hasilnya dipakai untuk klaim desain.
6. **Tahan laju di sekitar 6–8 req/s minimal 5–10 menit** untuk memastikan kapasitas yang bisa dipertahankan,
   karena tahap 2 menit tidak cukup (bagian 7).

## Reproduksi

```bash
PROXY_TOKEN="$(gcloud secrets versions access latest --secret=gateway-proxy-token --project=sippolusi)" python3 tests/load/run_load.py run
```
```bash
python3 tests/load/run_load.py analyze tests/load/results/20261202T033013Z
```
```bash
python3 tests/load/results/20261202T033013Z/server_evidence.py tests/load/results/20261202T033013Z
```

`continue_peak.py` di folder hasil adalah skrip yang dipakai untuk melanjutkan tahap *peak* setelah artefak di
bagian 5.1. Perintah kedua dan ketiga membaca Cloud Logging dan Cloud Monitoring (log disimpan 30 hari, metrik 6
minggu). Sejak revisi ini, `analyze` mempertahankan angka server yang tersimpan di `report.json` bila pembacaan gagal,
dan `server_evidence.py` berhenti dengan pesan galat.

**Alat uji sudah berubah setelah uji ini** (revisi review PR #134): urutan pasangan diacak, alpha digeser setiap
putaran, semua VU dimulai sebelum tahap, dan uji berhenti setelah *normal* yang gagal. Untuk mengulang uji ini persis,
pakai `route_load.js` dan `run_load.py` dari commit `b74debd`.

## Riwayat revisi

| Tanggal | Perubahan |
|---|---|
| 2 Desember 2026 | Versi awal (commit `b74debd`). |
| 2 Desember 2026 | Revisi 1 setelah review PR #134 (commit `edf23b3`). Data uji dan hasil mentah tidak berubah. |
| 2 Desember 2026 | Revisi 2 setelah review kedua PR #134. Data uji dan hasil mentah tidak berubah. |

**Isi revisi 1:**
- **Kapasitas.** "Kapasitas maksimum 10,1 req/s" diganti: sistem menjawab paling banyak ±7,5–8,5 req/s, antrean
  surut sampai 6,75 req/s, dan tahap terakhir yang lulus bila 429 dihitung sebagai kegagalan adalah 4,5 req/s
  (bagian 7 dan 5).
- **Throughput.** Rute sukses per detik kini dibagi lama tahap sebenarnya (140–152 s), bukan 120 s. *peak-5*
  menjadi 7,6, bukan 9,1.
- **429.** 690 dari Cloud Run, bukan 708; 18 sisanya dari cek prasyarat (bagian 3).
- **"Tanpa error".** Diganti "tanpa 5xx atau *timeout*", dan bagian 5 kini memberi penilaian bila 429 dihitung
  sebagai kegagalan.
- **Catatan baru.**
  - Perbandingan *cold* dan *normal* yang tidak setara (bagian 4).
  - Satu alpha per pasangan dan `dropped_iterations` yang tidak tersimpan (bagian 10).
- **`report.md` di folder hasil.** Baris *peak-6* kini menampilkan alasan berhenti, bukan "lulus".

**Isi revisi 2:**
- **Laju *peak-4*.** "Antrean surut sampai 6,75 req/s" diganti: hanya ±6,3 req/s yang terkirim (754 dari 810).
  Antreannya menyusut tetapi belum habis, dan ada 8 penolakan 429, jadi laju ini belum terbukti bisa dipertahankan.
- **Antrean *peak-5*.** Ditulis "tumbuh lalu tertahan di ±210", bukan "terus tumbuh".
- **Istilah.** Permintaan yang tidak dikirim k6 disebut "permintaan yang tidak terkirim", bukan penolakan.
- **Keterbatasan.** Kalimat tentang antrean *peak-5* di bagian 10 diselaraskan ("tertahan di ±210").
