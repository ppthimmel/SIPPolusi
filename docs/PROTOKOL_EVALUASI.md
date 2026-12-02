# Protokol evaluasi Spatial Downscaling Model

Protokol evaluasi model *spatial downscaling* PM2.5 dan NO2 (Dokumen Desain subbab 4.4, EAI-01, EAI-02, ABD-01).
Dataset versi **ds-v0.3.0** adalah basis evaluasi untuk seluruh baseline dan model berikut sampai versi baru
dibekukan.

**Target (Dokumen Desain, Tabel 5.1).** EAI-01: R² ≥ 0,60 dan RMSE minimal 10% lebih rendah daripada baseline pada
data uji. EAI-02: R² ≥ 0,50 pada lokasi yang tidak digunakan dalam pelatihan.

## Dataset basis

| Butir | Nilai |
|---|---|
| Versi | `ds-v0.3.0`, [`docs/experiments/ds-v0.3.0`](experiments/ds-v0.3.0/README.md) |
| Manifest | `manifest.json` (SHA-256 saat dibekukan `a8b1f372a5a6e2f5…`, commit `2964b51`), keutuhan diperiksa dengan `CHECKSUMS.sha256`. Catatan 2026-11-09: berkas ini ditulis ulang pada commit `afe202e` (dengan teks mojibake); `manifest.json` dan `CHECKSUMS.sha256` saat ini mencatat `2fa699d5e5037284…`. Berkas data tidak berubah |
| Ground truth | Ekspor PostgreSQL `sippolusi_ground_truth_20261006`, salinan di `source/` |
| Rentang | Time window 13 September 00.00 – 30 September 22.00 UTC (batas data pengamatan satelit dan Open-Meteo) |
| Wilayah | Grid 100 m EPSG:32748; 105 stasiun sensor darat di dalam bbox studi, 103 grup stasiun |
| Target | PM2.5 (38.211 label stasiun-jam) dan NO2 (5.372), dilatih dan dievaluasi terpisah. Satuan µg/m³, terverifikasi terhadap ISPU portal (`src/data_worker/scripts/check_ispu_units.py`) |
| Fitur | FeatureMatrix ST-GNN TI-AI-02 (`stgnn/`, versi fitur `63aa324632a35665`), L = 24 time window; termasuk prakiraan GEOS-CF (`geoscf_fcst_*`) dan kalender (jam/hari WIB) |

Snapshot ini immutable. Perubahan aturan, rentang, atau data menghasilkan versi baru. Data operasional di
PostgreSQL (`ground_truth.*`, `pollution.*`) terus berubah dan tidak dipakai langsung untuk evaluasi.

### Dataset aktif

Hanya ds-v0.3.0 dipakai. Aturan `shared_signal` mengecualikan kluster sensor dengan deret praktis identik lintas lokasi.

Revisi spesifikasi 27 Oktober 2026 menetapkan GEOS-CF analisis/prakiraan sebagai fitur atmosfer
pada pelatihan dan operasi; AOD dan MERRA-2 tidak masuk kontrak aktif. Tidak ada suku latar
aditif atau pergantian sumber akibat AOD kosong. Lihat [spesifikasi aktif](SPATIAL_MODEL_SPEC.md).

## Pembagian data

- **Grup stasiun:**
  - Stasiun pada sel 100 m yang sama, berjarak < 300 m, atau duplikat penyedia membentuk satu grup.
  - Grup adalah satuan split dan satuan fold, sehingga stasiun berimpit (mis. DKJ37 dan DKI98, 1 m) tidak pernah
    berada di sisi yang berbeda.
- **Blok temporal:**
  - train: 13–23 September;
  - val: 25–27 September;
  - test: 29 September 00.00 – 30 September 22.00 UTC.
  - Jeda antarblok 25 jam ≥ max(L, 24 jam), sehingga jendela masukan sampel val/test tidak memuat jam blok
    sebelumnya.
- **Split stasiun:** 73/15/15 grup dari 103 (train/val/test; pecahan konfigurasi 70/15/15 %), acak berstrata menurut tipe stasiun dan kota administrasi,
  seed 42.

## Protokol per target

| Target | Protokol utama | Protokol tambahan |
|---|---|---|
| PM2.5 | *Leave-one-station-out* per grup (103 fold) pada blok test; konfigurasi dipilih pada blok val | Split tetap blind ganda: pelatihan pada stasiun train × blok train, pemilihan pada stasiun val × blok val, pelaporan pada stasiun test × blok test |
| NO2 | *Leave-one-station-out* per grup (14 fold) pada blok test; konfigurasi dipilih pada blok val | Tidak ada; 14 stasiun tidak cukup untuk stasiun validasi terpisah |

**Aturan yang wajib diikuti setiap model:**

1. **Stasiun yang ditahan tidak dipakai.** Pada fold k, stasiun grup yang ditahan tidak dipakai untuk pelatihan,
   pemilihan konfigurasi, normalisasi target, maupun fitur berbasis sensor.
   - `dist_nearest_sensor_m` per fold tersedia di `splits/loso_sensor_distance.parquet`.
   - Untuk split tetap, `stgnn/features.parquet` sudah memakai stasiun train saja.
2. **Normalisasi hanya dari data train.**
   - Normalisasi fitur dan target di-fit hanya pada data train, yaitu `normalization.json`.
   - Statistik target NO2 tersedia per fold.
3. **Fitur hanya dari data yang tersedia pada waktu inferensi.**
   - Fitur pada time window t hanya memakai data dengan waktu tersedia ≤ akhir time window:
     - GEOS-CF `available_at_utc`;
     - `produced_at` satelit;
     - waktu terbit run Open-Meteo yang diasumsikan, yaitu awal run 6 jam + 8 jam.
   - Pemeriksaannya ada di `leakage_report.md`.
4. **Ground truth tidak diubah.** Label ground truth tidak diinterpolasi; time window tanpa label tidak dievaluasi.

## Metrik

Dihitung dalam µg/m³ kecuali R², per target, *pooled* atas seluruh stasiun-jam, dan sebagai median per stasiun:

- MAE;
- RMSE;
- bias (ŷ − y);
- R² = 1 − SSres/SStot;
- n stasiun-jam.

Galat prediksi dianalisis menurut stasiun, kota administrasi, jam WIB, jarak ke stasiun sumber terdekat, dan
ketersediaan data pendukung, seperti pada baseline TI-AI-04.

## Model yang dievaluasi pada ds-v0.3.0

| Model | Cara memakai dataset | Status |
|---|---|---|
| Baseline IDW (TI-AI-04) | `python -m spatial_model.evaluation.idw run --manifest docs/experiments/ds-v0.3.0/manifest.json --out <folder-baru>` | Run [`20261013T101200Z-idw-ds-v0.3.0-f6f15b8f`](experiments/TI-AI-04/runs/20261013T101200Z-idw-ds-v0.3.0-f6f15b8f/report.md) |
| ST-GNN | `read_stgnn_batch(docs/experiments/ds-v0.3.0/stgnn, t)`; split dari `splits/` atau kolom `split` pada `stgnn/labels.parquet` (PM2.5 blind ganda, `none` di luar split); fold dari `splits/loso_folds.parquet` | IDW-residual ST-GNN (basis IDW p = 2, k = 8). Split tetap, run GPU `847559c6`: RMSE test 18,37 vs IDW 18,74, IK 95% selisih [−0,58; −0,10], signifikan tetapi kecil dan eksploratif. LOSO, run `a7eabc1b`: 23,74 vs 24,00, IK 95% [−2,31; +1,85], tidak signifikan; terhadap IDW p = 1 seluruh stasiun (22,18) lebih buruk, IK 95% [+0,27; +2,98]. Checkpoint `847559c6` adalah versi PM2.5 yang terdaftar ([spesifikasi aktif](SPATIAL_MODEL_SPEC.md)) |
| Perbandingan interpolator dan model terlatih | [`experiments/model-comparison-ds-v0.3.0`](experiments/model-comparison-ds-v0.3.0/README.md): LOSO blok val untuk pemilihan, LOSO blok test untuk pelaporan | PM2.5: IDW p = 1 seluruh stasiun terpilih pada val (22,18); NO2: LightGBM seluruh fitur, target langsung (27,43), bergantung pada fitur geometri sensor dan perlu pemeriksaan sensor LCS-*. Yang dipasang di kode berbeda untuk PM2.5: IDW p = 2, k = 8 + koreksi ST-GNN, dengan IDW p = 2, k = 8 sebagai fallback ([spesifikasi aktif](SPATIAL_MODEL_SPEC.md)) |
| Algoritma pencarian rute A\* | Tidak memakai label secara langsung. Bobot polusi ruas (EdgeWeight) berasal dari Spatial Downscaling Model yang kinerjanya dilaporkan pada ds-v0.3.0, sehingga laporan rute menyebut versi dataset model tersebut | Mengikuti model yang dipakai |

## Hasil baseline IDW pada ds-v0.3.0

IDW power = 2, neighbors = 8, jarak meter pada EPSG:32748 (Tabel 3.8).

| Protokol | Target | n stasiun-jam | Stasiun | MAE | RMSE | R² | Bias | Rerata ground truth |
|---|---|---|---|---|---|---|---|---|
| LOSO per grup, blok test | PM2.5 | 4.358 | 97 | 17,32 | 24,00 | −0,04 | −1,57 | 31,72 |
| LOSO per grup, blok test | NO2 | 604 | 13 | 38,81 | 46,99 | 0,14 | +22,10 | 54,65 |
| Split tetap blind ganda | PM2.5 | 689 | 15 | 13,95 | 18,74 | 0,14 | −8,27 | 36,30 |

- **Konfigurasi terpilih pada blok val:**
  - PM2.5: power = 1 dengan seluruh stasiun (RMSE test 22,18 µg/m³, R² 0,11).
  - NO2: power = 2 dengan seluruh stasiun (RMSE test 44,66 µg/m³, R² 0,22).
- Seluruh perbandingan memakai stasiun, jam, dan versi dataset yang sama.

## Lihat juga

- [`docs/experiments/TI-AI-05/README.md`](experiments/TI-AI-05/README.md): model spasial yang dipasang
- [`notebooks/spatial_model/README.md`](../notebooks/spatial_model/README.md): menjalankan protokol lewat notebook
- [`docs/experiments/model-comparison-ds-v0.3.0/stgnn_idw_residual/ds-v0.3.0_loso_pm25_gpu_seed42_20261014_a7eabc1b/report.md`](experiments/model-comparison-ds-v0.3.0/stgnn_idw_residual/ds-v0.3.0_loso_pm25_gpu_seed42_20261014_a7eabc1b/report.md): ST-GNN PM2.5 LOSO (run a7eabc1b)
- [`docs/experiments/model-comparison-ds-v0.3.0/stgnn_idw_residual/ds-v0.3.0_fcst_calendar_gpu_seed42_20261014_847559c6/report.md`](experiments/model-comparison-ds-v0.3.0/stgnn_idw_residual/ds-v0.3.0_fcst_calendar_gpu_seed42_20261014_847559c6/report.md): ST-GNN PM2.5 split tetap (run 847559c6)
- [`docs/experiments/ds-v0.3.0/leakage_report.md`](experiments/ds-v0.3.0/leakage_report.md): laporan pemeriksaan kebocoran
- [`docs/experiments/ds-v0.3.0/split_stats.md`](experiments/ds-v0.3.0/split_stats.md): statistik pembagian data
- [`src/data_worker/spatial_model/data/snapshot/README.md`](../src/data_worker/spatial_model/data/snapshot/README.md): pembangun snapshot dataset
- [`docs/experiments/TI-AI-10/PROTOCOL.md`](experiments/TI-AI-10/PROTOCOL.md): protokol evaluasi model rute (MORL)
