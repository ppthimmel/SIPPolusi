# Changelog SIPPolusi

Konfigurasi dibekukan pada **1 Desember 2026, 08.51 UTC** (TI-DO-10, issue #33). Snapshot selalu menggambarkan
keadaan terkini (`generated_at`); setiap perubahan sesudah 08.51 tercatat di bawah. Keadaannya tercatat di
[`docs/devops/freeze/`](docs/devops/freeze/README.md): manifest rilis, snapshot konfigurasi teredaksi, dan templat
rahasia. Pemulihan: [`docs/devops/recovery-runbook.md`](docs/devops/recovery-runbook.md).

**Aturan setelah pembekuan.** Setiap perubahan pada apa yang di-*deploy* dicatat di bagian "Setelah pembekuan"
sebelum atau bersama perubahannya: tanggal, PR atau perintah, apa yang berubah, dan alasannya. CI menolak PR yang
mengubah konfigurasi *deploy* (`scripts/gcp/`, `deploy-gcp.yml`, `ci.yml`, konfigurasi gateway, NGINX frontend dan
observability, Dockerfile, snapshot) tanpa mengubah berkas ini (`scripts/ci/check_config_changelog.py`). Perubahan langsung di GCP (tanpa PR)
juga dicatat di sini, lalu snapshot diperbarui:
`python3 scripts/gcp/config_snapshot.py --write docs/devops/freeze/config-snapshot.json`.

## Setelah pembekuan

Format: `- YYYY-MM-DD — <PR atau perintah>: <apa yang berubah dan alasannya>. Snapshot: diperbarui/tidak perlu.`

- 2026-12-02 — PR #135 (issue #111): Cache API menyimpan graf jalan aktif dan bobot polusi
  window terbaru di memori. `POST /v1/routes` tidak lagi mengirim kueri bbox ke Cloud SQL per permintaan.
  - Alasan: uji beban 1 Desember gagal EDO-03 pada 1 req/s (4,1 % 503). Rute jauh yang berurutan masing-masing memegang
    sampai tiga koneksi selama 2–40 detik, sehingga pool habis. Detail dan verifikasi:
    [`docs/devops/route-memory-cache.md`](docs/devops/route-memory-cache.md).
  - Variabel baru dengan bawaan menyala: `OSM_CITY_GRAPH_CACHE`, `OSM_CITY_GRAPH_LOAD_TIMEOUT_S`,
    `POLLUTION_ROUTE_CACHE`, `POLLUTION_LATEST_WINDOW_TTL_S` (30 s), `POLLUTION_WINDOW_LOAD_TIMEOUT_S`. `deploy.sh`
    tidak berubah. Mematikan cache: *set* kedua `*_CACHE=false` pada `cache-api`.
  - Setelah review: selama data belum di memori, pembacaan rute lewat basis data dibatasi
    `OSM_ROUTE_FALLBACK_MAX_CONCURRENCY` (3) dengan waktu tunggu `OSM_ROUTE_FALLBACK_WAIT_S` (5 s), lalu 503
    `route_busy`. Pemanasan saat start-up tidak lagi dapat menggagalkan start-up.
  - Memori `cache-api` naik sekitar 300–400 MB per instance (batasnya 4 GiB).
  - Berlaku pada *deploy* sesudah PR digabung. Snapshot: tidak perlu untuk PR ini, karena konfigurasi Cloud Run tidak
    berubah.
- 2026-12-02, 01.43–01.51 UTC — `gcloud sql instances patch sippolusi-db --tier=db-custom-1-3840` dan
  `--insights-config-query-insights-enabled --insights-config-record-application-tags
  --insights-config-record-client-address` (langsung di GCP, atas keputusan pemilik): Cloud SQL dari `db-g1-small`
  (CPU bersama, 1,7 GB) ke `db-custom-1-3840` (1 vCPU khusus, 3,75 GB), dan Query Insights dinyalakan.
  - Alasan: uji beban #111 menunjukkan Cloud SQL sebagai komponen pertama yang menurun pada 1 req/s, dengan lonjakan
    CPU dan bacaan disk. Query Insights mencatat kueri berat pada uji ulang berikutnya.
  - Basis data restart beberapa menit (patch tier), di luar siklus Data Worker.
  - Biaya tetap naik dibanding `db-g1-small`; periksa tagihan.
  - Snapshot: **belum diperbarui**. `config_snapshot.py --check` melaporkan perubahan `tier`, tetapi juga
    `database_version: "POSTGRES_18" -> null`, karena `gcloud sql instances describe` mengembalikan `databaseVersion`
    kosong setelah patch. `--write` sekarang akan mencatat versi yang salah. Jalankan `--check` lagi, lalu `--write`
    setelah `databaseVersion` terbaca kembali. Perbedaan lain dalam `--check` berasal dari *deploy* CI sesudah pembekuan
    yang dicatat di atas.

- 2026-12-01 — PR #132: `scripts/gcp/deploy.sh cache_api` memakai `ROUTE_SOLVER_PROVIDER=weighted` (A* berbobot di
  proses Cache API), bukan `morl`. Bawaan `solver/config.py` dan `src/backend/osm/.env.example` ikut menjadi `weighted`.
  - Alasan: model rute bawaan kini weighted A*. Frontend meminta dua rute per pencarian (α = 0 dan α = 0,5; rute
    α = 1 adalah rute pembanding), dan weighted A* deterministik serta tidak bergantung pada registry model.
  - `morl` tetap tersedia lewat variabel yang sama (lihat `docs/devops/recovery-runbook.md`). `MLFLOW_TRACKING_URI`
    tetap di-*set*, jadi kembali ke `morl` cukup mengubah satu nilai.
  - Berlaku pada *deploy* sesudah PR digabung. Snapshot: diperbarui sesudah *deploy* itu
    (`python3 scripts/gcp/config_snapshot.py --write docs/devops/freeze/config-snapshot.json`); sampai saat itu
    snapshot masih mencatat `morl`, yang memang masih berjalan.
- 2026-12-01 — PR #131 (issue #111): alamat klien untuk *rate limiting* (PNF-05) di gateway dan frontend.
  - Masalah: gateway mempercayai `X-Real-IP` dari siapa pun (`set_real_ip_from 0.0.0.0/0`). Di Cloud Run tidak ada
    yang mengisi atau menghapus header itu. Akibatnya klien mana pun dapat mengambil *bucket* baru dengan mengirimnya:
    15 permintaan rute serentak dengan `X-Real-IP` berbeda semuanya 200, padahal tanpa header 6 lolos dan 9 ditolak
    429. Browser tanpa header pun memakai alamat proxy Google sebagai kuncinya, sehingga semua pengguna berbagi satu
    *bucket* per instance gateway.
  - Sekarang alamat klien adalah entri terakhir `X-Forwarded-For` (lewat `real_ip`; ditambahkan front end Cloud Run,
    tidak dapat diubah klien), atau `X-Sippolusi-Client-IP` bila `X-Sippolusi-Proxy-Token` sama dengan
    `GATEWAY_PROXY_TOKEN`. Frontend mengirim keduanya untuk browser. `X-Real-IP` tidak dibaca lagi di Cloud Run.
  - Secret baru `gateway-proxy-token` untuk `gateway` dan `frontend`, dibuat oleh `deploy.sh app-setup` (sekali, admin,
    sebelum *deploy*; dibuat 1 Desember). Versinya dipatok (`PROXY_TOKEN_VERSION=1` di `deploy.sh`) agar kedua layanan
    selalu memegang token yang sama; rotasi di `src/gateway/README.md`. Token tidak diteruskan ke Cache API.
  - Header alamat klien dapat diatur per platform (`GATEWAY_CLIENT_ADDRESS_HEADER`, `FRONTEND_CLIENT_ADDRESS_HEADER`):
    `X-Forwarded-For` (bawaan, Cloud Run) atau `X-Real-IP` (Railway).
  - Snapshot: perbarui setelah *deploy* (secret baru pada kedua layanan, tag dan digest image).
- 2026-12-01, 11.06–11.21 UTC — *deploy* CI dari merge PR #130 (`d5a2c89`): semua image aplikasi dibangun ulang, frontend
  dengan `npm ci`. Menggantikan *deploy* `266e93d` yang gagal. Snapshot: diperbarui bersama perbaikan gateway di atas.
- 2026-12-01, 10.26–10.31 UTC — `gcloud sql instances patch sippolusi-db --tier=db-g1-small` (langsung di GCP, atas
  keputusan pemilik): Cloud SQL dari `db-f1-micro` (CPU bersama, 0,6 GB) ke `db-g1-small` (CPU bersama, 1,7 GB).
  - Alasan: memori basis data terus 100 %. Pada 10.03–10.05 UTC heatmap yang di-*zoom out* melewati
    `statement_timeout` 6 detik dan rute gagal 503 setelah ~27 detik.
  - Sesudahnya: memori 41–49 %. Heatmap zoom 10 bersamaan dengan rute keduanya HTTP 200 (~3,5 dan ~4,2 detik).
    Dengan 5 heatmap zoom 10 serentak, rute tetap 200 (~12 detik), tetapi heatmap ditolak `surface_busy` atau melewati
    6 detik.
  - Biaya: ~19,9 ribu IDR per hari, naik ~13,9 ribu.
  - Basis data restart sekitar 5 menit, di luar siklus Data Worker.
  - Snapshot: diperbarui (`cloud_sql.sippolusi-db.tier`, satu-satunya perbedaan menurut `--check`).
- 2026-12-01 — PR #130: snapshot ditulis ulang setelah review (09.16 UTC): `secret_mounts` menjadi `volume_mounts`,
  tanpa perubahan konfigurasi.
- 2026-12-01 — PR #130: `src/frontend/Dockerfile` menyalin `package-lock.json` dan memakai `npm ci`, sehingga image
  frontend dibangun persis dari versi yang dikunci (misalnya `rollup` 4.64.0, bukan versi terbaru saat build). Alasan:
  isu terbuka 3, *deploy* `266e93d` gagal. Frontend kini hanya memakai npm: `pnpm-lock.yaml` dihapus dan diabaikan
  git, supaya kedua *lockfile* tidak menyimpang dan membuat `npm ci` gagal.
  - Kedua *lockfile* tidak identik: 30 dari 130 paket berbeda. `package-lock.json` mengunci versi yang sedikit lebih
    lama, misalnya `rollup` 4.64.0 (pnpm 4.68.8, ditambah 25 paket platform `@rollup/rollup-*`), `postcss` 8.5.29
    (8.5.34), `@mapbox/tiny-sdf` 2.2.0 (2.3.0, dibawa `maplibre-gl`), `source-map-js`, dan `@types/estree`.
  - Yang pernah membangun dengan pnpm menguji versi yang sedikit lebih baru daripada yang akan dikirim image.
  - Dengan versi `package-lock.json`: `vitest` 212 lulus, `tsc --noEmit` bersih, `npm run build` berhasil.
  - Versi yang lebih baru dapat diambil dengan `npm update` lalu commit `package-lock.json`. Snapshot: perbarui
  setelah *deploy* CI dari merge PR ini (tag dan digest semua image aplikasi berganti).
- 2026-12-01 — PR pelatihan terjadwal NO₂ (`spatial_model.pipeline`): menambah `scripts/gcp/jobs/model-training.yaml`
  dan target `deploy.sh model-training` (tidak termasuk `all`), aturan alert `ModelTrainingFailed`, `ARG GIT_SHA` di
  `src/data_worker/Dockerfile` dan `GIT_SHA=${{ github.sha }}` di build-args `deploy-gcp.yml` (supaya laporan dan bundle
  mencatat commit; image tidak punya git). Alasan: pelatihan ulang NO₂ yang dulu manual (ds-v0.4.0) menjadi job bulanan
  yang berhenti di alias `candidate`; promosi tetap keputusan tim.
  - Tidak ada yang berubah di GCP oleh PR ini: job, Cloud Scheduler `model-training-monthly` (dibuat PAUSED), dan izin
    `run.invoker` dibuat dengan tangan setelah merge (`scripts/gcp/README.md`, "Pelatihan terjadwal NO2") dan dicatat di
    sini saat dikerjakan. Kode inferensi dan alias `production` tidak disentuh.
  - Merge ke `dev` men-*deploy* image `data-worker` baru lewat CI. Jalur Data Worker yang ada tidak berubah perilakunya
    (hanya `ds-auto-*` diterima sebagai versi dataset dan `git` yang tidak ada tidak lagi menggagalkan pembuatan snapshot).
  - Snapshot: perbarui setelah job dan scheduler benar-benar dibuat di GCP.

## 1.0.0 — Pembekuan konfigurasi (1 Desember 2026)

Rilis final untuk penyerahan proyek. Versi setiap layanan dan model: [manifest](docs/devops/freeze/release-manifest.md).

- **Aplikasi:** image commit `61d63e97c471` (kode aplikasi sama dengan kepala `dev` `349f163`), di Cloud Run
  `asia-southeast2`: `frontend`, `gateway`, `cache-api`, `model-registry`, job `data-worker` setiap jam.
- **Model:**
  - rute `morl-route-policy:1`;
  - NO₂ `spatial-downscaling-no2:2` (XGBoost + koreksi IDW, `ds-v0.4.0`);
  - PM2.5 IDW p=1 seluruh stasiun di dalam Data Worker (`idw-p1-k0`);
  - confidence berbasis galat LOSO (ambang provisional).
- **Observability:** Prometheus, Alertmanager, dan *exporter* di VM `observability-vm` (e2-small); Grafana dan
  Pushgateway di Cloud Run per request.
- **Basis data:** Cloud SQL PostgreSQL 18 + PostGIS `db-f1-micro` (sejak 10.31 UTC `db-g1-small`, lihat "Setelah
  pembekuan"), graf jalan `jakarta-20261005`.

### Ditambahkan dalam rilis ini (TI-DO-10)

- Manifest rilis, snapshot konfigurasi teredaksi, dan templat rahasia (`docs/devops/freeze/`).
- `scripts/gcp/config_snapshot.py`: snapshot GCP hanya-baca dengan pemindaian kredensial, dan pemeriksaan
  penyimpangan (`--check`).
- Runbook pemulihan dan *rollback* GCP dengan urutan layanan dan pemeriksaan pascapemulihan.
- Job CI `test / config changelog`: perubahan konfigurasi *deploy* wajib disertai entri changelog.

### Isu operasional terbuka saat pembekuan

1. **Cloud SQL tanpa backup.** `sippolusi-db` tidak punya backup otomatis, point-in-time recovery, maupun deletion
   protection; riwayat SPKU, riwayat siklus, dan registry MLflow tidak dapat dipulihkan bila instance hilang
   (runbook, bagian 1). Keputusan pemilik.
2. **Budget alert belum dipasang.** Hanya pemilik akun billing yang dapat membuatnya.
3. **Build image frontend tidak dapat direproduksi; deploy CI `266e93d` gagal karenanya.**
   - `src/frontend/Dockerfile` hanya menyalin `package.json` lalu menjalankan `npm install`, sehingga
     `package-lock.json` (yang mengunci `rollup` 4.64.0) diabaikan dan setiap build mengambil versi terbaru.
   - Build `266e93d` berjalan dua menit setelah `rollup` 4.69.2 terbit (08.41.59 UTC), sebelum *tarball*-nya tersedia
     di CDN npm (HTTP 404). Commit itu sendiri tidak mengubah frontend, dan produksi tetap di `61d63e9` (kode aplikasi
     sama).
   - Diperbaiki di PR #130 (lihat "Setelah pembekuan"): `package-lock.json` disalin dan dipasang dengan `npm ci`.
     *Deploy* CI dari merge PR itu menggantikan yang gagal.
4. **`VITE_GPS_SPOOF=on` masih aktif** di build frontend (`deploy-gcp.yml`). Ini sementara untuk evaluasi usability,
   yang selesai 30 November.
5. **Server GEOS-CF NCCS tidak stabil.**
   - HTTP 504 dan *timeout* sejak 29 November.
   - DAS tanpa blok `time` untuk run 2026-11-30 09z (30 November, 20.15–21.15 UTC).
   - Earthdata mengumumkan penghentian GrADS Data Server. Alternatif: berkas datashare `.nc4` atau Zarr S3.
6. **Uji beban (#111) dan uji lanjutan usability (#127)** belum dikerjakan.
7. **Railway** berhenti karena batas pemakaian dan bukan bagian produksi. Data lama tidak dipindahkan. Menutupnya
   tidak dapat dibatalkan; keputusan pemilik.
8. **Belum teruji di produksi:**
   - *timer* ulang Alertmanager (`sippolusi-alertmanager-retry`), karena secret tidak pernah gagal dibaca saat *boot*;
   - email alert nyata, yang menunggu alert nyata berikutnya.
9. **Peluang penghematan** (tidak diterapkan):
   - Data Worker 1 vCPU / 2 GiB (pemakaian ≤ 55 % CPU, ≤ 30 % memori);
   - kebijakan pembersihan Artifact Registry;
   - fitur grid Data Worker yang dihitung ulang per polutan setiap jam.

### Perubahan sejak deploy GCP (18 November – 1 Desember 2026)

- **Deploy dan operasi:**
  - deployment GCP dan deploy otomatis dari `dev` (#106, #107);
  - `EARTHDATA_TOKEN` (#109);
  - observability dan alert (#116), dipindahkan ke VM untuk memangkas biaya Cloud Run dari ~50 ribu menjadi ~13 ribu
    IDR per hari untuk stack itu (#128, #129).
- **Data Worker:**
  - nilai metrik Pushgateway dengan seluruh digit (#117);
  - sumbu waktu GEOS-CF dari DAS (#118).
- **Model:**
  - dataset `ds-v0.4.0` (#110);
  - NO₂ XGBoost + koreksi IDW (#115, #121);
  - confidence berbasis galat LOSO dan PM2.5 IDW p=1 (#123, #125);
  - evaluasi akhir TI-AI-12 (#104).
- **Backend dan frontend:**
  - batas kueri heatmap agar tidak menggagalkan rute (#122);
  - penyedia weighted A* (#120);
  - antarmuka peta baru (#119).
- **Registrasi dan pengujian:**
  - registrasi model dari *bucket* (TI-DO-10b, #105);
  - PostGIS 18-3.6 untuk uji (TI-DO-10c, #108);
  - perbaikan uji Windows (#124).
- **Dokumentasi:** laporan usability testing (#126).

## Riwayat sebelum pembekuan

- **Fondasi, 30 September – 14 Oktober.**
  - Repositori dan lingkungan (TI-DO-01, #36–#38).
  - Pengumpul SPKU (#40), dataset dan baseline downscaling (TI-AI-01 #43 #44, TI-AI-04 #42, TI-AI-05 #46).
  - Model rute awal (TI-AI-02 #47, TI-AI-03 #48, A* #45).
  - Kontrak data dan pembaca cache (TI-SE-01/03/04, #49).
  - Konfigurasi build dan runtime (TI-DO-02, #50).
- **Integrasi, 26 – 30 Oktober.**
  - Perbandingan model `ds-v0.3.0` (#51).
  - Solver dan Route Model di backend (TI-SE-07, #52–#54), API publik (TI-SE-08, #55), status antarmuka (TI-SE-09, #56).
  - Data Worker terjadwal (TI-DO-07, #57), konektor sumber sekunder (TI-SE-02, #63), inferensi grid terdaftar
    (TI-AI-05, #64).
  - Jaringan privat (TI-DO-04, #58), NGINX final (TI-DO-05, #59), CI/CD (TI-DO-06, #60), logging dan health check
    (TI-DO-08, #62), uji end-to-end (TI-SE-10, #65).
  - Perbaikan #61, #66–#69.
- **Model dan fitur, 2 – 4 November.**
  - Lingkungan pelatihan dan MORL (TI-AI-08/09/10, #72 #73 #76 #77 #83).
  - Paket dan versi kedua model (TI-AI-11, #84 #89).
  - Policy MORL di backend (TI-SE-07b, #92).
  - Pencarian lokasi (TI-SE-12, #80), navigasi GPS (TI-SE-13, #82), stabilisasi runtime lokal (TI-SE-11, #81).
  - Kontrak data lengkap (TI-SE-01, #70).
  - Perbaikan #71 #74 #85 #87 #88 #93.
- **Persiapan pembekuan, 11 – 19 November.**
  - Stack lokal setara Railway (TI-DO-10, #94), audit dokumentasi (TI-DO-10d, #98).
  - Policy MORL scalarized (TI-AI-11, #100), muat ulang policy tanpa restart (TI-SE-07c, #101).
  - Perbaikan #102 #103.
  - Lalu deploy GCP (lihat di atas).
