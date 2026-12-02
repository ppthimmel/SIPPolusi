# Spatial Downscaling Model

Dataset: **ds-v0.3.0**. Grid 100 m → agregasi ruas berbobot panjang → `EdgeWeight`.

[Spesifikasi aktif](../../../docs/SPATIAL_MODEL_SPEC.md) menetapkan GEOS-CF sebagai fitur
pelatihan dan operasi, tanpa pergantian AOD/MERRA-2 atau suku latar aditif setelah prediksi.

| Polutan | Model | Keluaran |
|---|---|---|
| PM2.5 | IDW (p = 2, k = 8) + koreksi ST-GNN | `max(0, IDW + target_scale × correction)` |
| NO₂ | XGBoost + koreksi IDW, seluruh 62 fitur (ds-v0.4.0) | `max(0, IDW p = 2, k = 8 + koreksi)` |

Pemilihan ini adalah keputusan implementasi. Hasil PM2.5 belum menunjukkan keuntungan konsisten
terhadap interpolator yang disetel. Keuntungan NO₂ sensitif terhadap geometri dan bias jaringan sensor;
hasil pada stasiun tidak membuktikan akurasi pada seluruh grid. Rekomendasi
[laporan perbandingan](../../../docs/experiments/model-comparison-ds-v0.3.0/README.md#rekomendasi) (IDW p = 1
seluruh stasiun untuk PM2.5) belum diterapkan; fallback tetap IDW p = 2, k = 8 (`configs/idw_baseline.toml`).

NO₂ memakai XGBoost + koreksi IDW sejak [perbandingan ds-v0.4.0](../../../docs/experiments/model-comparison-ds-v0.4.0/README.md):
model ini terpilih pada validasi LOSO (RMSE val 35,95; test 37,65 terhadap IDW p = 1 seluruh stasiun 47,28).
Keunggulannya atas LightGBM kecil: pada 25 seed (CPU) RMSE val 35,37 ± 0,86 terhadap 35,78 ± 0,44, test setara
(36,86 terhadap 36,70); lihat [pemeriksaan seed](../../../docs/experiments/model-comparison-ds-v0.4.0/README.md), bagian "Notebook vs repository and seed spread").
Parameternya (`configs/xgboost.json`) belum di-*tune*. Bundle LightGBM NO₂ (`configs/lightgbm.json`) tetap diterima
registry dan Worker; keluarga yang diizinkan per polutan ada di `SERVING_FAMILIES` (`configs/__init__.py`).

## Organisasi

```text
spatial_model/
├── models/       # ST-GNN, LightGBM, XGBoost, dan IDW
├── data/         # grid, observasi/QC, fitur, validasi dan snapshot/
├── evaluation/   # metrics.py bersama; idw/, stgnn/, lightgbm/ (juga XGBoost)
├── inference/    # pipeline, Worker, serving, agregasi, confidence, cache
├── artifacts/    # bundle model dan registry MLflow/MinIO
├── configs/      # konfigurasi ST-GNN, LightGBM, XGBoost, IDW, snapshot
└── training/     # perintah train, register, promote, package, register-route
```

`models/stgnn/` dan `models/lightgbm/` memuat implementasi dan training masing-masing model. XGBoost memakai
panel, fitur, desain, dan `train()` yang sama dengan LightGBM (`train(..., family="xgboost")`); `models/xgboost/`
hanya berisi pembuatan dan pemuatan model, dan `models/tabular.py` memuat berkas native kedua keluarga.
API orkestrasi tetap tersedia melalui `spatial_model.inference`; perintah training tetap
`python -m spatial_model.training`. Package root hanya memuat entry point dan dokumentasi.

Perintah evaluasi IDW: `python -m spatial_model.evaluation.idw`.
Perintah snapshot: `python -m spatial_model.data.snapshot`.
Implementasi IDW bersama tetap berada di `models/idw.py`; `evaluation/idw/` menjalankan eksperimen.

Kedua model terlatih memakai nama modul yang sama: `model.py` untuk model/prediksi,
`data.py` untuk masukan spesifik model, dan `train.py` untuk fitting. ST-GNN juga memerlukan
`preprocessing.py` dan `sensors.py`. IDW cukup satu modul karena tidak memiliki proses fitting.
Normalisasi observasi dan fallback grid berada di `inference/fallback.py`; indeks paparan
berada di `inference/exposure.py`. Pembacaan sensor/QC berada di `data/observations.py`.
`inference/runtime.py` tidak mengimpor pipeline; pipeline mengorkestrasi runtime.
Helper kriging dan bootstrap eksperimen berada di `evaluation/comparison.py`.

Konfigurasi yang dipelihara hanya berada di `configs/`: `stgnn.json`, `lightgbm.json`,
`idw_baseline.toml`, dan `ds-v0.3.0.toml`. Training memakai JSON model; evaluasi IDW dan
runtime memakai TOML IDW yang sama. Argumen CLI mengatur run (epoch, fold, perangkat, seed);
`THREADS` dapat mengganti jumlah thread LightGBM. Bundle baru merekam konfigurasi dan hash
berkas konfigurasi. Salinan konfigurasi dalam snapshot dan hasil eksperimen adalah provenance beku.

[Verifikasi standardisasi](../../../docs/experiments/TI-AI-05/standardization_verification.json)
mencatat prediksi dan metrik yang identik sebelum/sesudah pemindahan modul dan konfigurasi
(PM2.5 fixed split satu epoch; NO₂ LOSO fold 0).

- [Notebook training](../../../notebooks/spatial_model): satu notebook per model, memanggil Python yang sama.

Notebook riset kini mendukung kedua target pada kedua keluarga model: PM2.5 dengan
`fixed_split` atau `loso`, NO₂ hanya `loso`. Lihat [panduan manual](../../../notebooks/spatial_model/README.md)
untuk pengaturan target/protokol, satu atau seluruh fold, evaluasi checkpoint, dan ringkasan cakupan.
API `train(..., target=..., protocol=..., fold=...)` dipakai notebook; CLI di bawah tetap memakai
pasangan produksi semula. Bundle riset merekam `model_family` terpisah dari target; serving menolak
pasangan eksperimen PM2.5 LightGBM atau NO₂ ST-GNN. Flag registrasi/promosi notebook nonaktif secara bawaan.

## Training

Dari `src/data_worker`, dengan dependensi `requirements.txt`:

```bash
python -m spatial_model.training train pm25 --snapshot ../../docs/experiments/ds-v0.3.0 --out ../../.cache/training/pm25 --device cpu
# Model NO₂ produksi (bawaan): XGBoost + koreksi IDW pada ds-v0.4.0 (snapshot dibangun ulang dengan scripts/dataset_extension/); `--snapshot` wajib untuk NO₂
python -m spatial_model.training train no2 --snapshot <ds-v0.4.0> --out ../../.cache/training/no2
# Model NO₂ LightGBM sebelumnya, hanya bila diminta eksplisit
python -m spatial_model.training train no2 --family lightgbm --snapshot ../../docs/experiments/ds-v0.3.0 --out ../../.cache/training/no2-lgbm
```

Gunakan folder baru per run. `--resume` melanjutkan ST-GNN dari `progress.pt`, termasuk optimizer,
scheduler dan RNG. `--fold N` memakai grup LOSO pada dataset. Checkpoint PM2.5 dipilih pada validation,
termasuk epoch nol (IDW). Satu epoch hanya smoke test. Test tidak dipakai memilih checkpoint.
ST-GNN memuat 24 jam fitur termasuk prakiraan GEOS-CF dan kalender; target-group readings dikeluarkan
dari baseline label dan receptive field saat training. NO₂ melatih XGBoost (`--family xgboost`, bawaan)
dengan target `label − IDW(p = 2, k = 8)` (`resid_idw`); prediksi `max(0, IDW + keluaran model)`.
`--family lightgbm` melatih LightGBM sebelumnya (parameter full-feature dari eksperimen ds-v0.3.0, target langsung).

Bundle memuat bobot, preprocessing, fitur berurutan, satuan, stasiun sumber, parameter, versi pustaka,
hash dataset/kode dan metrik. ST-GNN memakai `idw_residual_v1`, LightGBM format native `model.txt`, XGBoost
`model.json` (pustaka `xgboost-cpu` di image Worker).

## Pelatihan terjadwal

`python -m spatial_model.pipeline run` (Cloud Run Job `model-training`, jadwal bulanan; runbook:
[`scripts/gcp/README.md`](../../../scripts/gcp/README.md#pelatihan-terjadwal-no2)) melatih ulang model NO₂ produksi
(XGBoost + koreksi IDW, resep dan hyperparameter sama) dan **berhenti di alias `candidate`**. Ia tidak pernah memanggil
`promote`, `promote_candidate`, atau memberi alias `production` (uji AST di `tests/test_training_pipeline.py`);
promosi tetap keputusan tim lewat job `model-register`. PM2.5 tidak dilatih: produksi adalah IDW p=1 seluruh stasiun,
dan job hanya melaporkan IDW PM2.5 sebagai pemantauan.

| Langkah | Isi |
|---|---|
| S0 | kunci `training/LOCK` (< 12 jam: keluar `skipped_locked`, exit 0), baca `state.json` |
| S1–S2 | ekspor `ground_truth.station`/`observation` dari Cloud SQL (read-only, streaming) lalu `convert_ground_truth_csv`; dengan dump Railway di `training/base/railway-ground-truth-csv/` urutannya [Railway, GCP baru] |
| S3–S4 | `backfill_features` (grup 0–3). Tanpa basis: seluruh rentang dengan lookback per sumber (GEOS-CF/Open-Meteo 3 hari, Sentinel-5P 10 hari, Landsat 200 hari) dan hasilnya langsung menjadi `dataset_processed`. Dengan basis (`state.json` atau `training/base/dataset_processed/`): mulai `data_end_utc − 3 hari` lalu `merge_backfill`. VIIRS tidak di-backfill (`viirs/daily.parquet` kosong, `ntl_available = 0`) |
| S5 | `config.toml` `ds-auto-YYYYMMDD` dari `configs/ds-v0.4.0.toml`; hanya `version`, `scope` dan `blocks` berubah. Jeda pengumpulan ≥ 3 jam menjadi jendela eksklusi `[a, b + 24 jam]`. Rentang kurang dari `test + val + min_train + 2` hari: status `insufficient_data` (exit 0, bukan kegagalan, tanpa alert) |
| S6 | `build_snapshot` + `verify_checksums`; kebocoran harus lolos (G1) |
| S7 | LOSO NO₂ semua fold (`train(..., family="xgboost", seed=42)`), baris val/test digabung (pooled); IDW p=1 seluruh stasiun pada baris yang sama |
| S8 | IDW PM2.5 p=1 seluruh stasiun dan p=2 k=8 (pemantauan; catatan bila p=2 k=8 menang pada validasi) |
| S9 | gerbang: G1 kebocoran lolos; G2 RMSE val kandidat ≤ 0,90 × IDW p=1 seluruh stasiun; G3 ≥ 12 fold berlabel dan ≥ 1.000 baris test; G4 paket lolos `verify_package`. Test RMSE hanya dilaporkan (peringatan bila kandidat tidak lebih baik) |
| S10 | bila lolos dan bukan `--dry-run`/`--no-register`: serving fit, `package`, salin ke `<bucket MLflow>/artifacts/incoming/spatial/no2/<model_version>/` (tidak menimpa), `register_from_bucket` → alias `candidate` |
| S11–S12 | `report.json` dan `report.md` di `training/runs/<run_id>/`, `state.json` (hanya `ok` atau `insufficient_data`, bukan `--dry-run`), metrik ke Pushgateway (`job=model_training`) |

`python -m spatial_model.pipeline config|gates` menjalankan S5 atau S9 saja (uji). Opsi `run`: `--dry-run`,
`--no-register`, `--skip-backfill`, `--test-days/--val-days/--min-train-days`, `--root`, `--mlflow-root`, `--work-dir`,
dan `--force-register-for-test` (hanya bila `MLFLOW_TRACKING_URI` mengarah ke localhost). Snapshot `ds-auto-*`
diterima oleh pelatihan, evaluasi, dan bundle (`configs.is_supported_dataset`) tetapi **bukan** pengganti snapshot
resmi `ds-vX` untuk laporan penelitian. Di Windows, `loso_check.py` mengimpor `torch` lebih dulu sebelum runtime native
lain; di image Linux hal itu tidak diperlukan.

## Evaluasi checkpoint

Evaluasi terpisah tidak melatih ulang atau mem-fit preprocessing. Training memanggil evaluator yang
sama setelah pemilihan checkpoint; validation untuk early stopping tetap berada dalam training.
Folder `evaluation/` memuat metrik bersama dan evaluator tiap model.

```bash
python -m spatial_model.evaluation stgnn --snapshot ../../docs/experiments/ds-v0.3.0 --checkpoint ../../.cache/training/pm25/best.pt --out ../../.cache/evaluation/pm25
python -m spatial_model.evaluation xgboost --snapshot <ds-v0.4.0> --checkpoint ../../.cache/training/no2-fold0 --out ../../.cache/evaluation/no2-fold0
python -m spatial_model.evaluation idw run --manifest ../../docs/experiments/ds-v0.3.0/manifest.json --out ../../.cache/evaluation/idw
```

Gunakan `--split val`, `test`, atau `both` (bawaan). ST-GNN juga menerima `--device`,
`--batch-size`, dan `--threads`. Gunakan folder keluaran baru. Evaluator memverifikasi hash snapshot
dan kebijakan sensor checkpoint. Laporan mencakup prediksi Parquet, metrik pooled/per stasiun,
serta `evaluation.json` berisi hash checkpoint, snapshot, protokol, dan split.
Checkpoint dengan hash snapshot berbeda ditolak; metadata checkpoint lama tidak ditulis ulang
agar tampak cocok. Gunakan snapshot yang identik atau latih ulang pada snapshot saat ini.

LightGBM dan XGBoost memakai evaluator yang sama; perintah `lightgbm`/`xgboost` harus sesuai `model_family`
checkpoint (checkpoint keluarga lain ditolak). Keduanya memerlukan
checkpoint `--fold N` dari training LOSO. Serving fit tanpa fold memakai semua
stasiun dan tidak menghasilkan klaim evaluasi LOSO; `metrics.json` mencatat status `not_evaluated`.
ST-GNN mempertahankan protokol checkpoint (fixed split atau LOSO) dan perbandingan IDW berpasangan.

[Verifikasi pemisahan evaluator](../../../docs/experiments/TI-AI-05/evaluation_verification.json):
prediksi dan metrik identik antara keluaran training dan evaluator terpisah untuk PM2.5
(satu epoch, fixed split) dan NO₂ (LOSO fold 0). Ini verifikasi workflow, bukan benchmark baru.

## MLflow dan MinIO

Metadata MLflow disimpan di PostgreSQL; payload di bucket MinIO `mlflow`, lewat *artifact proxy* registry.
Klien hanya perlu `MLFLOW_TRACKING_URI`; kunci *object storage* hanya dipegang service `model_registry`.
Gunakan endpoint localhost untuk training pada host, hostname service untuk kontainer.
Kredensial tidak disimpan dalam model atau notebook.

```bash
python -m spatial_model.training register ../../.cache/training/pm25/bundle
python -m spatial_model.training register ../../.cache/training/no2/bundle
python -m spatial_model.training promote pm25 1
python -m spatial_model.training promote no2 1
python -m spatial_model.training package ../../.cache/training/pm25/bundle
python -m spatial_model.training register-route <folder-paket-rute>
```

`package` menulis `package.json` (format paket TI-AI-11) ke bundle; `register` memverifikasinya bila ada.
`register-route` mendaftarkan paket policy rute `morl-route-policy`. Di Railway, tempat registry hanya dapat dijangkau
lewat jaringan privat, `register-from-bucket <awalan>` mendaftarkan bundel atau paket yang diunggah ke *bucket*,
lewat *artifact proxy* registry dan tanpa kunci S3; `promote route <versi>` memberi `production` pada policy rute.
Prosedurnya: [`src/model_registry/README.md`](../../model_registry/README.md#mendaftarkan-model-dari-bucket-railway-ti-do-10b).

Nama registry: `spatial-downscaling-pm25` dan `spatial-downscaling-no2`. Registrasi membuat versi
dan alias `candidate`. Promotion memverifikasi bundle sebelum menetapkan `production`.
Worker menyelesaikan alias sekali per run, merekam versi konkret, mengunduh lewat MLflow,
dan memverifikasi hash pada cache lokal `SPATIAL_MODEL_CACHE`.

## Inferensi dan cache

Worker membaca 24 jam sensor dengan QC/hourly aggregation yang sama dengan baseline.
Sejak commit `5e5c9bf`, fitur lingkungan dibaca dari *feature store* PostgreSQL yang diisi siklus setiap jam
(skema `features`, `StoreSourceReader` pada `inference/runtime.py`, aturan *as-of* sama dengan `SourceReader`). `SPATIAL_FEATURE_ROOT`, bila diatur, menunjuk
keluaran preprocessing (`dataset_processed`) sebagai gantinya, untuk run luring dan reproduksi; image Worker tidak
memuat `dataset_processed`.
Fitur mengikuti aturan waktu tersedia dataset; input masa depan ditolak. ST-GNN memakai tile
dengan halo satu hop, LightGBM diproses dalam batch. IDW fallback diterapkan per polutan secara mandiri.
Nilai hilang berbeda dari nol.

Ruas dipotong pada batas sel. Konsentrasi ruas adalah `Σ(length × concentration) / Σ(length)` atas
potongan dengan nilai tersedia. Indeks paparan dihitung sesudah agregasi. `model_metadata` merekam
sumber, versi dan alasan fallback per polutan; identitas cache mengikat input, model, grid dan graf.
Confidence mengikuti galat LOSO per polutan, sumber estimasi, dan pita jarak ke sensor terdekat
(`configs/confidence.json`, `inference/confidence.py`); skor sel adalah minimum kedua polutan. Ambang
kategori masih provisional ([kalibrasi](../../../docs/experiments/confidence-calibration-ds-v0.4.0/README.md)).
PM2.5 dihitung di Worker sebagai IDW p = 1 seluruh stasiun (`SPATIAL_PM25_VERSION=idw-p1-k0`, default);
`production` memakai bundle ST-GNN terdaftar.

Setiap penulisan cache wajib menyimpan trace di PostgreSQL: `inference_run`,
`grid_prediction`, dan potongan ruas–sel, dengan tautan `EdgeWeight.trace_run_id`. Potongan hanya
bergantung pada graf dan grid, jadi disimpan sekali per isi (`edge_cell_set`, dikenali
`pieces_sha256` manifest, dan `edge_cell_piece`) dan dirujuk `inference_run.edge_cell_set_id`;
run lama masih memakai `edge_cell`. `model_metadata` per ruas disimpan sekali per nilai berbeda
dalam satu run (`edge_metadata`). Writer menolak
trace yang hilang atau tidak merekonstruksi konsentrasi, indeks paparan, dan confidence ruas.
Cache dan trace di-commit dalam satu transaksi; kegagalan membatalkan keduanya. Run ID
immutable mengikat versi model, fingerprint input, graf/grid, versi format trace, dan kebijakan
confidence. Retensi menghapus window dan trace bersamaan. Parquet lokal tetap opsional.

Backend mengembalikan `trace_run_id` bersama bobot dan menyediakan
`GET /v1/pollution/edge-weights/{edge_id}/trace?time_window_start=latest` untuk sel, panjang,
nilai sumber, metadata model, waktu, dan checksum. Baris historis tidak diberi trace sintetis:
endpoint mengembalikan `legacy_unavailable`; pipeline menghitung ulang jika window tersebut
diproses kembali. Penelusuran dijamin selama window cache masih dipertahankan.

Sebelum memperbarui backend/cache API:

```bash
psql "$DATABASE_URL" -f database/spatial_migration.sql
```

Worker menerapkan migrasi idempoten saat `init_db`. Cache writing tetap opt-in:
`DOWNSCALE_WRITE_CACHE=1`; retensi `DOWNSCALE_KEEP_WINDOWS` (bawaan 6). Penulisan atomik, backend
hanya membaca window `complete`. Metadata bertambah tanpa mengganti kolom konsentrasi yang ada.

## Verifikasi

Dari root proyek, stack terisolasi:

```bash
docker compose -p sippolusi-spatial-verify -f docker-compose.spatial-verification.yml up -d --build
```

Test utama: `tests/test_registered_spatial.py`, `tests/test_spatial_edgeweight.py`.
[Hasil eksperimen](../../../docs/experiments/model-comparison-ds-v0.3.0/README.md) dan
[laporan TI-AI-05](../../../docs/experiments/TI-AI-05/README.md) membedakan hasil historis dan verifikasi integrasi.
Replay historis bukan bukti feed operasional terbaru; Worker pada waktu sekarang tetap memerlukan
pembaruan data sumber. Deployment Railway terpisah dari verifikasi lokal.

## Runtime terverifikasi

LightGBM dipatok 4.6.0: versi 4.7.0 gagal pada native label construction Windows untuk dataset ini,
sementara 4.6.0 berhasil. Versi pustaka per model dicatat dalam bundle. Pada environment Conda Windows
`base2` di mesin pengembangan, urutan pemuatan pustaka native dapat memicu konflik DLL/OpenMP.
Verifikasi notebook 2 November 2026 berhasil dengan NumPy dimuat sebelum PyTorch;
gunakan environment ML terpisah dan jangan menonaktifkan pemeriksaan duplikasi OpenMP.

Perintah verifikasi lengkap dari root, setelah environment menunjuk stack lokal terisolasi:

```bash
export MLFLOW_TRACKING_URI=http://127.0.0.1:15000
export TEST_DATABASE_URL=postgresql://spatial_test:spatial_test@127.0.0.1:15432/spatial_test
python scripts/verify_spatial_models.py --pm25 .cache/training/pm25 --no2 .cache/training/no2
```

`TEST_DATABASE_URL` wajib menunjuk database lokal `spatial_test`. Script menolak host/database lain.
Laporan ringkas disimpan pada `docs/experiments/TI-AI-05/registered_verification.json`.

## Lihat juga

- [`docs/PROTOKOL_EVALUASI.md`](../../../docs/PROTOKOL_EVALUASI.md): protokol evaluasi
- [`src/data_worker/spatial_model/data/snapshot/README.md`](data/snapshot/README.md): pembangun snapshot
- [`src/data_worker/spatial_model/evaluation/idw/README.md`](evaluation/idw/README.md): baseline IDW
- [`checkpoints/README.md`](../../../checkpoints/README.md): lokasi checkpoint lokal
- [`docs/experiments/TI-AI-11/README.md`](../../../docs/experiments/TI-AI-11/README.md): pemaketan model (`package`, `register-route`)
- [`src/model_registry/README.md`](../../model_registry/README.md): registry model
- [`src/data_worker/feature_store/README.md`](../feature_store/README.md): feature store, sumber fitur inferensi
- [`src/backend/pollution/README.md`](../../backend/pollution/README.md): pembaca cache di Cache API
