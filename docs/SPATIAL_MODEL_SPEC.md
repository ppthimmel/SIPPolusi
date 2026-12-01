# Spesifikasi Spatial Downscaling Model

Revisi **27 Oktober 2026**, diselaraskan dengan implementasi TI-AI-05 atas keputusan pemilik
proyek. Dokumen ini menetapkan kontrak aktif dan menggantikan ketentuan pergantian sumber
AOD/MERRA-2 pada rancangan sebelumnya. Dokumen Desain Word di direktori ini diperbarui pada
bagian keputusan arsitektur, antarmuka, sumber data, risiko, dan kasus uji terkait.

## Estimasi dan sumber atmosfer

> **Revisi 29 November 2026.** PM2.5 produksi adalah **IDW p = 1 seluruh stasiun**, dihitung langsung
> di Worker (`SPATIAL_PM25_VERSION=idw-p1-k0`, default kode), karena tidak ada model terlatih yang
> mengalahkannya pada LOSO ds-v0.4.0 (RMSE test 23,01 vs 24,19 untuk IDW p = 2, k = 8;
> [laporan](experiments/model-comparison-ds-v0.4.0/README.md)). Model ST-GNN terdaftar tetap bisa
> dipakai dengan `SPATIAL_PM25_VERSION=production`. NO₂ produksi adalah XGBoost + IDW corr
> (`spatial-downscaling-no2` versi 2). Confidence kini berbasis galat (lihat "Fallback dan confidence").
> Butir di bawah yang bertentangan dengan catatan ini sudah tidak berlaku.

- Dataset aktif adalah **ds-v0.3.0**; snapshot dan hasil eksperimen tidak diubah oleh revisi ini.
- PM2.5: `max(0, IDW + target_scale × correction)` dengan koreksi ST-GNN. Basis IDW memakai
  p = 2, k = 8 (`spatial_model/models/stgnn/sensors.py`).
- NO₂: LightGBM seluruh 62 fitur, target konsentrasi langsung, hasil minimal nol.
- Pasangan ini adalah keputusan implementasi pemilik proyek dan berbeda dari rekomendasi
  [laporan perbandingan model](experiments/model-comparison-ds-v0.3.0/README.md#rekomendasi)
  (IDW p = 1 seluruh stasiun untuk PM2.5). Versi PM2.5 yang terdaftar dengan alias `production`
  (`spatial-downscaling-pm25` versi 1) adalah checkpoint split tetap run `847559c6`
  (RMSE test 18,37 vs IDW 18,74), bukan fold LOSO. NO₂ terdaftar sebagai `spatial-downscaling-no2`
  versi 1 (LightGBM *serving fit*, alias `candidate` dan `production`, dikemas untuk kontrak 1.1.0)
  sejak 4 November 2026; siklus Worker pada window `2026-11-04T06:00Z` memakai kedua model terdaftar
  dengan `fallback_cells` 0 ([verifikasi end-to-end TI-SE-10](https://github.com/ppthimmel/SIPPolusi/issues/10)).
- IDW p = 2, k = 8 adalah fallback per polutan ketika model tidak dapat dimuat, misalnya registry
  tidak dapat dijangkau; itu bukan model yang dipasang.
- Analisis dan prakiraan **GEOS-CF** menjadi fitur regional pada pelatihan dan operasi,
  dengan satuan dan urutan fitur sesuai bundle. Data hanya boleh dipakai apabila tersedia
  pada waktu inferensi. Pemetaan ke 100 m tidak menghasilkan pengukuran baru 100 m.
- AOD MAIAC dan MERRA-2 berada di luar kontrak fitur aktif. Tidak ada kewajiban pergantian
  sumber berdasarkan ketersediaan AOD, tidak ada penalti confidence khusus AOD, dan tidak
  ada konsentrasi background tambahan yang dijumlahkan setelah prediksi.
- `background_source` tetap kosong karena model aktif tidak memakai komponen aditif terpisah.
  Kehadiran GEOS-CF sebagai fitur tidak mengubah arti kolom tersebut.

## Fallback dan confidence

Model atau riwayat wajib yang tidak tersedia memicu IDW **secara independen per polutan**.
IDW fallback memakai p = 2, k = 8 dari `spatial_model/configs/idw_baseline.toml`.
Hasil polutan yang berhasil dipertahankan. `model_metadata` mencatat sumber, versi konkret,
alasan fallback, dan sumber yang digunakan ruas. Konsentrasi tidak tersedia tetap kosong;
nilai kosong tidak boleh diubah menjadi nol.

Confidence (revisi 29 November 2026) mengikuti **besar galat yang diharapkan, bukan metode**. Untuk tiap
polutan, sumber estimasi (`idw_p2_k8`, `idw_p1_all`, `idw_xgboost_residual`, `lightgbm`, …; fallback `idw`
dicari dengan power dan neighbors aktualnya, konfigurasi tanpa kalibrasi dianggap tak dikenal) dan pita jarak ke
sensor terdekat polutan itu, RMSE LOSO ds-v0.4.0 dibagi rerata observasi menjadi galat relatif `e`, lalu
`c = interp(e, [0, high_max, low_min, zero_at], [1; 0,7; 0,4; 0])`. Batas kategori (rendah < 0,4 ≤ sedang
< 0,7 ≤ tinggi) jatuh tepat pada ambang galat relatif yang diterima tim. Ambang saat ini **provisional**
(`high_max` 0,4, `low_min` 0,7, `zero_at` 1,4) dan menunggu keputusan tim; pita dan ambang ada di
`spatial_model/configs/confidence.json`, kalibrasinya di
[`experiments/confidence-calibration-ds-v0.4.0`](experiments/confidence-calibration-ds-v0.4.0/README.md).
Tidak ada lagi batas 0,39 untuk IDW. Galat tidak boleh turun terhadap jarak (pita yang melanggar
digabung), jadi confidence tidak naik terhadap jarak; di luar jarak terkalibrasi skor meluruh
`exp(−(d − d_max)/3000)`. Skor sel adalah minimum dari kedua polutan yang punya estimasi, lalu
diagregasi berbobot panjang ke ruas. Nilai ini indikator galat rata-rata, bukan probabilitas kebenaran.
Antarmuka pengguna harus menjelaskan sifat estimasi dan kategori confidence; tidak boleh menyebut adanya
penalti AOD. Respons rute membawa `estimation.pollutant_sources` (metode per polutan) agar antarmuka dapat
menyebut bahwa PM2.5 berasal dari interpolasi sensor darat saja meskipun sumber gabungannya `hybrid`. Metode itu
dihitung dari semua ruas berestimasi pada subgraf permintaan dan sel grid yang dilaluinya, bukan dari satu baris
time window: `mixed` bila model dan IDW sama-sama dipakai, `mixed_idw` bila hanya beberapa varian IDW. Model PM2.5
terdaftar yang memilih epoch nol (IDW murni) diberi nama dan kalibrasi IDW miliknya sendiri (p=2 k=8), bukan
parameter fallback. Dokumen
Desain Word (Tabel 3.8, UT-SDM-06) sudah diperbarui sesuai kebijakan ini.
Verifikasi tampilan frontend berada di ruang lingkup frontend, bukan bukti penyelesaian TI-AI-05.

## Agregasi dan penelusuran wajib

Ruas dipotong pada batas sel dalam EPSG:32748. Konsentrasi per polutan dihitung sebagai
`Σ(length_m × concentration) / Σ(length_m)` atas potongan dengan nilai polutan tersedia.
Indeks paparan dihitung sesudah agregasi. Panjang seluruh potongan dan nilai kosong disimpan
agar hasil dapat dihitung ulang, termasuk ruas yang melewati beberapa sel.

Setiap **penulisan cache baru melalui Worker** wajib menyimpan:

| Rekaman | Isi |
|---|---|
| `pollution.inference_run` | Run ID immutable, awal/akhir window, versi graf dan model, metadata per polutan, fingerprint input, GridSpec, konfigurasi, dan checksum trace |
| `pollution.grid_prediction` | Sel, koordinat, nilai PM2.5/NO₂, confidence, dan sumber per polutan |
| `pollution.edge_cell_set`, `pollution.edge_cell_piece` | Pasangan ruas–sel dan panjang potongan dalam meter, disimpan sekali per isi (`pieces_sha256`) dan dirujuk `inference_run.edge_cell_set_id`; run sebelum November 2026 memakai `pollution.edge_cell` |
| `pollution.edge_metadata` | Setiap `model_metadata` per ruas yang berbeda dalam satu run, dirujuk `edge_pollution.metadata_id` |
| `pollution.edge_pollution.trace_run_id` | Tautan dari EdgeWeight ke run sumbernya |

Writer menolak trace yang hilang atau tidak merekonstruksi nilai ruas. Seluruh trace dan
EdgeWeight ditulis dalam **satu transaksi PostgreSQL**; status `complete` hanya terlihat
sesudah commit. Run ID yang sama tidak boleh menerima trace berbeda. Keluaran Parquet lokal
tetap opsional dan tidak menjadi syarat penelusuran cache. Trace bertahan selama window cache
dipertahankan; retensi menghapus cache dan trace bersama.

Migrasi bersifat aditif. Baris historis tetap dapat dibaca dengan `trace_run_id = null` dan
status trace `legacy_unavailable`; tidak dibuat provenance sintetis untuk data historis.
Pemanggilan ulang pipeline pada window lama tanpa trace menghitung ulang dan melengkapi trace.

## Acceptance criteria TI-AI-05

1. Model terdaftar menghasilkan konsentrasi grid dengan kontrak fitur dan aturan waktu tersedia.
2. Setiap EdgeWeight baru memiliki versi model, window, dan trace sel/panjang yang tersimpan
   atomik serta dapat dibaca ulang tanpa berkas lokal.
3. Sumber dan fallback dibedakan per polutan; nilai kosong tetap dibedakan dari nol.
4. Agregasi menangani ruas multisel dan dapat direkonstruksi dari trace.
5. Cache kompatibel dengan kontrak EdgeWeight dan backend; data historis tetap terbaca.

Trace dapat dibaca melalui
`GET /v1/pollution/edge-weights/{edge_id}/trace?time_window_start=latest`, atau window UTC
tertentu. Endpoint ini read-only. Apply `src/data_worker/database/spatial_migration.sql`
sebelum menjalankan backend/Worker baru pada basis data yang sudah ada.

## Bukti

[provenance_verification.json](experiments/TI-AI-05/provenance_verification.json) mencatat
replay historis lokal dengan model nyata, MLflow/MinIO, dua sel, satu ruas multisel,
cache PostgreSQL/PostGIS, pembacaan backend, dan rekonstruksi saat artefak lokal dimatikan.
Ini bukti integrasi lokal, bukan klaim akurasi seluruh kota atau deployment Railway.

## Lihat juga

- [`docs/PROTOKOL_EVALUASI.md`](PROTOKOL_EVALUASI.md): protokol evaluasi dan status model
- [`docs/experiments/model-comparison-ds-v0.3.0/README.md`](experiments/model-comparison-ds-v0.3.0/README.md): bukti perbandingan model (rekomendasinya IDW p=1)
- [`docs/experiments/model-comparison-ds-v0.3.0/stgnn_idw_residual/ds-v0.3.0_loso_pm25_gpu_seed42_20261014_a7eabc1b/report.md`](experiments/model-comparison-ds-v0.3.0/stgnn_idw_residual/ds-v0.3.0_loso_pm25_gpu_seed42_20261014_a7eabc1b/report.md): ST-GNN PM2.5 LOSO (a7eabc1b)
- [`docs/experiments/model-comparison-ds-v0.3.0/stgnn_idw_residual/ds-v0.3.0_fcst_calendar_gpu_seed42_20261014_847559c6/report.md`](experiments/model-comparison-ds-v0.3.0/stgnn_idw_residual/ds-v0.3.0_fcst_calendar_gpu_seed42_20261014_847559c6/report.md): ST-GNN PM2.5 split tetap (847559c6), checkpoint yang terdaftar
- [`src/data_worker/spatial_model/README.md`](../src/data_worker/spatial_model/README.md): kode training, inferensi, dan cache
- [`src/data_worker/dataset_processed/geos-cf/README.md`](../src/data_worker/dataset_processed/geos-cf/README.md): fitur GEOS-CF
- [`src/backend/pollution/README.md`](../src/backend/pollution/README.md): pembaca cache polusi di Cache API
