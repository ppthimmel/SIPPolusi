# `pollution`: Akses Spatial Pollution Cache DB untuk Backend

Kontrak TimeWindow/EdgeWeight, satuan dan pemetaan writer/reader (TI-SE-01):
[`data-contracts-TI-SE-01.md`](../../../docs/software/data-contracts-TI-SE-01.md).

Modul baca-saja ke schema `pollution` (estimasi PM2.5/NO₂ per ruas per time window). Modul ini
adalah pasangan dari [`../osm`](../osm/README.md): pool koneksi, skema galat, dan aplikasinya
(`osm.app`) dipakai bersama. Rujukan Dokumen Desain: Tabel 3.3 (`TimeWindow`, `EdgeWeight`),
Tabel 3.11 (`read_pollution_weight`), Tabel 3.15 (`IPollutionWeightRead`), Tabel 3.17 (skema).

Baris ditulis oleh Spatial Downscaling Model lewat
[`src/data_worker/spatial_model/inference/cache.py`](../../data_worker/spatial_model/inference/cache.py)
(`write_pollution_weight`, TI-AI-05). Graf OSM ditulis oleh
[`src/data_worker/osm_cache`](../../data_worker/osm_cache/README.md) (`write_road_graph`).
Bukti TI-SE-04: [VERIFICATION.md](VERIFICATION_TI-SE-04.md).

## Trace sel sumber

`EdgeWeight.trace_run_id` mengacu ke run yang menyimpan GridSpec, window, versi model,
fingerprint input, prediksi sel, dan panjang potongan ruas–sel di PostgreSQL. Baca melalui
`GET /v1/pollution/edge-weights/{edge_id}/trace?time_window_start=latest` atau window UTC tertentu.
Endpoint mengembalikan `available` beserta manifest/checksum dan sel sumber; baris historis
tanpa trace mengembalikan `legacy_unavailable` dan tetap dapat dibaca melalui endpoint bobot.
Trace tidak bergantung pada direktori artefak Worker. Retensi cache menghapus trace terkait.

Jalankan [migrasi aditif](../../data_worker/database/spatial_migration.sql) sebelum upgrade
backend pada basis data lama. Trace baru dan bobot ditulis atomik oleh Worker; backend tetap
read-only. [Spesifikasi aktif](../../../docs/SPATIAL_MODEL_SPEC.md) menjelaskan kontrak GEOS-CF
dan batas interpretasi confidence.

## Aturan pembacaan

- **Hanya time window berstatus `complete`.** Time window yang masih `writing` tidak pernah
  terbaca, sehingga Backend tidak melihat penulisan setengah jalan.
- **`latest`** berarti time window `complete` terakhir. Time window tertentu dipilih dengan
  `time_window_start` (UTC, tepat di awal jam).
- **Filter yang tersedia:**
  - `bbox` (index GiST pada `geom`);
  - `graph_version` (default `active`, yaitu hanya baris yang diestimasi untuk graf aktif;
    baris dari graf lama tidak dipasang ke `edge_id` baru);
  - `mode` (opsional, hanya ruas yang boleh dilalui `walk`/`bike`).

  Baris yang tersaring dihitung di `excluded` per alasan.
- **`data_stale = true`** bila time window berakhir lebih dari 3 jam lalu
  (`POLLUTION_STALE_AFTER_S`). Datanya tetap dikembalikan (Tabel 3.15).
- **Status yang dapat dibedakan:**

  | Kondisi | Respons |
  |---|---|
  | Data tersedia | 200 |
  | Data kedaluwarsa | 200 dengan `"data_stale": true` |
  | Cache kosong (belum ada time window `complete`) | 503 `cache_unavailable`, `"reason": "cache_empty"` |
  | Time window tertentu masih `writing` | 503 `cache_unavailable`, `"reason": "cache_empty"` |
  | Time window tertentu tidak ada | 404 `not_found` |
  | Basis data tidak dapat dihubungi | 503 `cache_unavailable`, `"reason": "database_unavailable"` |
  | Kueri melewati batas waktu | 503 `cache_unavailable`, `"reason": "query_timeout"` |

## Endpoint (`/v1/pollution`)

| Method | Path | Fungsi |
|---|---|---|
| GET | `/windows?limit=` | Daftar time window (terbaru dulu), time window `complete` terakhir, `data_stale` |
| GET | `/edge-weights?bbox=&time_window_start=&mode=&graph_version=` | `read_pollution_weight`: EdgeWeight satu time window di dalam bbox |
| GET | `/edge-weights/{edge_id}/trace?time_window_start=` | Sel grid sumber dan panjang agregasi untuk satu ruas di cache |

- `time_window_start`: `latest` (default) atau ISO 8601, mis. `2026-10-13T05:00:00Z`.
- `graph_version`: `active` (default), `all` (tanpa filter), atau nama versi.
- `bbox` sama dengan `/v1/osm` (maks. `OSM_MAX_BBOX_KM2`, default 25 km²).

Contoh respons ada di [VERIFICATION.md](VERIFICATION_TI-SE-04.md). Cache polusi di Railway
`development` diisi sejak 27 Okt (`DOWNSCALE_WRITE_CACHE=1`,
[`docs/ti-se-10/LAPORAN.md`](../../../docs/ti-se-10/LAPORAN.md)). Pada basis data yang belum
punya time window `complete` (misalnya basis data lokal baru), `/edge-weights` menjawab 503
`cache_empty` sampai Data Worker menulis time window pertama.

## Konfigurasi

| Variabel | Default | Keterangan |
|---|---|---|
| `POLLUTION_STALE_AFTER_S` | `10800` | Batas umur time window sebelum `data_stale = true` |
| `POLLUTION_WEIGHTS_WORK_MEM` | `32MB` | `work_mem` khusus kueri EdgeWeight (`SET LOCAL` di transaksi read-only kueri itu); kosong = bawaan server |
| `POLLUTION_SURFACE_MAX_CONCURRENCY` | `2` | Kueri heatmap (`/v1/exposure-surface`) yang boleh memegang koneksi bersamaan, per instans |
| `POLLUTION_SURFACE_WAIT_S` | `1.0` | Lama permintaan heatmap menunggu slot sebelum dijawab 503 `surface_busy`; `0` = tanpa menunggu (slot kosong tetap dipakai) |
| `POLLUTION_SURFACE_STATEMENT_TIMEOUT_MS` | `6000` | `statement_timeout` khusus kueri heatmap (`SET LOCAL`) |
| `POLLUTION_ROUTE_CACHE` | `true` | Bobot window terbaru dan `model_metadata` disimpan di memori untuk rute ([`route-memory-cache.md`](../../../docs/devops/route-memory-cache.md)) |
| `POLLUTION_LATEST_WINDOW_TTL_S` | `30` | Lama window terbaru dipakai ulang sebelum DB ditanya lagi; `0` = setiap kali |
| `POLLUTION_WINDOW_LOAD_TIMEOUT_S` | `120` | `statement_timeout` dan batas waktu klien untuk memuat satu window utuh |

Variabel koneksi (`DATABASE_URL`, `OSM_STATEMENT_TIMEOUT_MS`, dll.) sama dengan modul `osm`.

### Heatmap tidak boleh menggagalkan rute

Kueri heatmap dan perencanaan rute memakai pool koneksi yang sama (`OSM_POOL_MAX_SIZE`, bawaan 10).
Heatmap yang di-zoom out mengagregasi ratusan ribu baris `edge_pollution`. Saat peta digeser, Frontend
membatalkan dan mengirim ulang permintaan (debounce 500 ms, batas 5 s), tetapi kueri yang dibatalkan
tetap berjalan di server sampai `statement_timeout` (25 s di GCP). Pada 28 November 2026, mencari rute
sambil zoom out di Cloud SQL `db-f1-micro` membuat kueri-kueri itu memenuhi pool. Akibatnya
`/v1/routes` dijawab 503 `query_timeout` dan `database_unavailable (TimeoutError)` sampai instans di-restart.

Kini kueri heatmap dibatasi tiga hal:

- **Slot.** Paling banyak `POLLUTION_SURFACE_MAX_CONCURRENCY` kueri heatmap memegang koneksi sekaligus,
  sehingga rute selalu punya sisa koneksi. Batas ini per instans: di GCP `cache-api` punya `maxScale` 2,
  jadi paling banyak 4 koneksi heatmap, dan pool 2 × 10 koneksi dari sekitar 25 yang diizinkan `db-f1-micro`.
  Slot membatasi koneksi, bukan CPU basis data: pada instans sekecil itu dua agregasi heatmap tetap dapat
  memperlambat kueri rute.
- **Tunggu singkat.** Permintaan yang tidak mendapat slot dalam `POLLUTION_SURFACE_WAIT_S` dijawab
  503 `cache_unavailable` dengan `reason: surface_busy` tanpa menyentuh pool. Frontend sudah
  menangani galat heatmap: heatmap sebelumnya tetap tampil dengan tanda redup, dan rute tidak terpengaruh.
- **Batas waktu sendiri.** Kueri heatmap memakai `POLLUTION_SURFACE_STATEMENT_TIMEOUT_MS` lewat `SET LOCAL`
  dalam transaksi read-only, sedikit di atas batas 5 s Frontend. Koneksi lain di pool tetap memakai
  `OSM_STATEMENT_TIMEOUT_MS`.

### Rute jarak jauh

> **Usang untuk Cache API (2 Desember 2026).** Uraian di bawah menjelaskan pembacaan bobot dari basis data per
> permintaan. Sejak issue #111, rute dilayani dari bobot window terbaru yang disimpan di memori, dan basis data hanya
> dibaca sampai window itu termuat. Lihat [`docs/devops/route-memory-cache.md`](../../../docs/devops/route-memory-cache.md).

Kueri EdgeWeight ikut dihitung dalam `statement_timeout` 1,5 detik, termasuk waktu mengirim baris ke Cache API.
Untuk perjalanan 9 km diagonal (±64 ribu ruas), kueri lama melewati batas itu (503 `query_timeout`).
Penyebabnya dua:

- **Lineage per ruas:** `model_metadata`, `trace_run_id`, dan `written_at` hampir sama untuk setiap baris
  satu run, tetapi `model_metadata` saja ±0,3 kB per baris yang dikirim. Data Worker menyimpan setiap
  nilai berbeda sekali per run (`pollution.edge_metadata`, dirujuk `edge_pollution.metadata_id`);
  baris yang ditulis sebelumnya masih membawa salinannya sendiri. Planner rute tidak memakainya, jadi
  `read_pollution_weight(..., lineage=False)` tidak membacanya; ketiga kolom itu bernilai bawaan
  (`None`, `{}`, `None`). `/edge-weights` tetap membaca lineage lengkap. `metadata_id` (satu bilangan
  per baris) tetap dibaca, sehingga planner mengambil `pollutant_sources` rute dari beberapa baris
  `edge_metadata` saja (`model_metadata_by_id`, `POLLUTION_PROVENANCE_STATEMENT_TIMEOUT_MS`, bawaan
  1000 ms). Bila pencarian itu gagal, rute tetap dihitung dengan `pollutant_sources` kosong.
- **`work_mem` 4 MB:** join ke `osm.road_edge` dan pengurutan tumpah ke disk. Kueri ini kini memakai
  `POLLUTION_WEIGHTS_WORK_MEM` lewat `SET LOCAL`, sehingga koneksi lain di pool tetap memakai bawaan server.

Diukur 27 Oktober 2026 di PostgreSQL Railway (`EXPLAIN (ANALYZE, SERIALIZE BINARY)`, bbox 106,8315–106,9196 BT,
6,2238–6,3310 LS):

| Kueri | Waktu server termasuk serialisasi | Data dikirim | Join dan sort |
|---|---|---|---|
| Sebelumnya (`_SQL_WEIGHTS`, `work_mem` 4 MB) | 718–2.662 ms | 40,8 MB | Tumpah ke disk |
| Planner rute (`lineage=False`, `work_mem` 32 MB) | 519 ms | 12,4 MB | Di memori |

## Menjalankan

Modul ini ikut berjalan di Cache API. Cara menjalankannya, baik lokal, Docker, maupun Railway,
sama dengan [`../osm/README.md`](../osm/README.md#menjalankan-dan-menguji). Endpoint
`/v1/pollution` muncul di `http://localhost:8001/docs` lengkap dengan contoh input.

## Menguji

Ada dua jenis tes:

- **Unit tes** (`test_models.py`, `test_api.py`, `test_weights_query.py`): tanpa database.
- **Uji alur tulis → baca** (`test_cache_flow.py`): menulis dengan kode Data Worker
  (`write_road_graph`, `write_pollution_weight`), lalu membaca dengan Backend (repository dan
  HTTP API). Uji ini **menulis** ke basis data, jadi hanya dijalankan ke PostgreSQL + PostGIS
  **lokal** ([`../testdb`](../testdb/docker-compose.yml)). Host selain localhost ditolak. Setiap
  uji membuat basis data baru dan menghapusnya setelah selesai.

Dari root repo:

1. Nyalakan basis data uji lokal (PostgreSQL 18 + PostGIS 3.6, sama dengan Railway):

   ```bash
   docker compose -f src/backend/testdb/docker-compose.yml up -d
   ```

2. Pasang dependensi tes. Dengan venv dari README `osm` yang sudah aktif, dari `src/backend`:

   ```bash
   pip install -r pollution/requirements-dev.txt
   ```

3. Jalankan tes dari `src/backend/pollution`:

   ```bash
   cd pollution
   pytest -m "not cacheflow"                                                    # unit
   TEST_DATABASE_URL=postgresql://test:test@localhost:55432/test pytest         # semua
   ```

   Tanpa `TEST_DATABASE_URL`, uji alur dilewati. Hasil terbaru ada di CI
   ([`docs/devops/ci-cd.md`](../../../docs/devops/ci-cd.md)).

4. Tes penulis graf di Data Worker (dari `src/data_worker`, dengan dependensi yang sama):

   ```bash
   TEST_DATABASE_URL=postgresql://test:test@localhost:55432/test pytest tests/test_osm_cache_writer.py
   ```

5. Matikan basis data uji. Datanya ada di tmpfs, jadi ikut hilang:

   ```bash
   docker compose -f src/backend/testdb/docker-compose.yml down
   ```

Di Mac Apple Silicon, image `postgis/postgis` berjalan lewat emulasi amd64
(`platform: linux/amd64`). Start pertama butuh beberapa detik lebih lama.

## Lihat juga

- [`src/data_worker/spatial_model/README.md`](../../data_worker/spatial_model/README.md): sisi penulis cache
- [`docs/experiments/TI-AI-05/README.md`](../../../docs/experiments/TI-AI-05/README.md): bukti EdgeWeight dan jejak inferensi
