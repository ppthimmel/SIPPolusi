# Verifikasi pelatihan terjadwal NO₂ (`model-training`)

Rencana: `RENCANA_TRAINING_TERJADWAL_NO2.md` (dokumen serah terima, belum ada di repositori). Kode:
`src/data_worker/spatial_model/pipeline/`. Runbook: [`scripts/gcp/README.md`](../../scripts/gcp/README.md#pelatihan-terjadwal-no2).

**Status:** kode dan pengujian lokal selesai; verifikasi end-to-end di GCP (rencana §6) **belum dijalankan**, karena
butuh image hasil merge ke `dev`, job `model-training` dibuat, dan izin `run.invoker`.

## Yang sudah diverifikasi secara lokal

| Pemeriksaan | Hasil |
|---|---|
| Unit test `tests/test_training_pipeline.py` (konfigurasi, jeda, gerbang, orkestrasi `--dry-run`, kunci, `insufficient_data`, jalur tanpa basis dan dengan P1, larangan promosi, laporan, metrik) | lulus; uji ekspor PostgreSQL memakai fixture `db` dan **dilewati** di laptop ini (tanpa Docker; Postgres lokal minta kata sandi dan tanpa PostGIS), jadi hanya terverifikasi di CI |
| Regresi baseline: IDW p=1 seluruh stasiun, NO₂ LOSO, snapshot `docs/experiments/ds-v0.3.0` (14 fold) | val **46,143**, test **45,547** (acuan 46,14 / 45,55): cocok. Dihitung oleh `loso.idw_baseline_tables` |
| Regresi kandidat (seed 42 dua kali identik; pooled sama dengan `loso_check.py`) | lihat bagian di bawah |
| Konfigurasi bangkitan dengan P1 dan `end_window` ds-v0.4.0 | semua baris selain `version` dan `blocks` identik dengan `configs/ds-v0.4.0.toml` |
| `deploy.sh` (`bash -n`), `model-training.yaml` dan berkas aturan Prometheus (parse YAML) | sintaks valid; `promtool test rules` **belum dijalankan** (tidak ada di laptop; dijalankan CI lewat Docker) |
| P3: retensi `ground_truth.observation` | tidak ada `DELETE`, `TRUNCATE`, atau retensi pada tabel itu di `spku/` dan `ground_truth.py` |

## Keputusan yang menyimpang atau menafsirkan rencana

- **Dukungan `ds-auto-*`.** `SUPPORTED_DATASETS` hanya memuat `ds-v0.3.0` dan `ds-v0.4.0`, sehingga pelatihan, evaluasi,
  dan bundle menolak snapshot otomatis. `configs.is_supported_dataset` kini menerima juga `ds-auto-YYYYMMDD`.
- **`git` tidak ada di image.** `build.py::_git` memanggil `git` tanpa penanganan; sekarang jatuh ke env `GIT_SHA`
  (ditambahkan di `Dockerfile` dan build-arg `deploy-gcp.yml`). `bundles.py` sudah menanganinya lewat `GIT_COMMIT`.
- **`first_window` tanpa P1** memakai `ceil_hour(observasi pertama) + 24 jam` (16 Nov 07:00 untuk data mulai 06:30),
  sesuai angka di rencana, bukan `floor_hour`.
- **≥ 72 jam label per blok** dipakai sebagai `min(72, panjang nominal blok)`: blok validasi 2 hari pada konfigurasi uji
  (`--val-days 2`) hanya 48 jam dan akan selalu gagal bila batasnya mutlak 72.
- **Run tanpa basis** menulis hasil backfill langsung ke `runs/<id>/dataset_processed/` (bukan `backfill/`), karena
  itulah `dataset_processed` untuk run itu; `geos-cf/grid100m_geoscf_lookup.parquet` dihitung dari grid aktif dan
  `viirs/daily.parquet` dibuat kosong (SourceReader mewajibkan keduanya).
- **Baseline IDW** dihitung satu kali dengan semua stasiun sebagai sumber: `spatial_features` sudah mengecualikan
  stasiun satu grup dengan baris yang diprediksi, jadi hasilnya sama persis dengan hitungan per fold (diuji).
- **`folds_with_labels`** = fold yang punya baris val atau test.
- **Rollback.** `promote_candidate` (`PROMOTE=`) hanya menerima versi yang sedang `candidate`, dan `REGISTER_PREFIX` untuk
  paket terdaftar tidak mengubah alias. Prosedur yang benar: `python -m spatial_model.training promote no2 <versi>`
  lewat job `model-register` (ditulis di runbook; belum dieksekusi di GCP).
- **Sumber IAM:** job memakai `sippolusi-tools`; `deploy.sh model-register` memakai `sippolusi-app`. Tidak diubah.

## Rencana §6 (setelah merge)

| # | Langkah | Status |
|---|---|---|
| 1 | `deploy.sh model-training`; eksekusi `--dry-run` dengan blok pendek; periksa `report.md`; catat puncak memori | belum |
| 2 | eksekusi `--no-register`; `state.json` terisi dan `runs/<id>/dataset_processed` ada | belum |
| 3 | eksekusi blok bawaan: `insufficient_data`, exit 0, tanpa alert, backfill memakai basis dari `state.json` | belum |
| 4 | registrasi: diuji ketika gerbang bisa lolos; sementara `register-dir` lokal dengan `--force-register-for-test` | belum |
| 5 | kegagalan sengaja (`DATABASE_URL` salah): `ModelTrainingFailed` menyala, `LOCK` terhapus | belum |
