# Data rute di memori Cache API (issue #111)

Berlaku sejak 2 Desember 2026. Dokumen ini menggantikan uraian lama bahwa setiap `POST /v1/routes` membaca graf jalan
dan bobot polusi dari basis data. Uraian lama itu ada di `src/backend/pollution/README.md` ("Rute jarak jauh"),
`src/backend/planner/README.md` (R6–R9), dan `docs/devops/recovery-runbook.md` ("Cloud SQL mudah jenuh").

**Ringkasnya.** Cache API (`cache-api`) memuat graf jalan aktif dan bobot polusi window terbaru ke memori, masing-masing
sekali. Subgraf dan bobot setiap rute dipotong dari memori itu, sehingga rute tidak lagi mengirim kueri berat ke Cloud
SQL per permintaan. Selama data belum dimuat, rute tetap membaca basis data seperti sebelumnya.

## 1. Masalah: uji beban 1 Desember 2026

Uji beban #111 (branch `test/load-stress-111`, `tests/load/results/20261201T131145Z/`) gagal EDO-03 pada fase *normal*
1 req/s: 28 dari 682 permintaan (4,1 %) dijawab 503 `cache_unavailable` (`TimeoutError`). Semua 503 itu datang dari
`pool.acquire` di `src/backend/osm/db.py`: tidak ada koneksi pool yang bebas dalam 5 detik.

Penyebabnya terlihat setelah setiap permintaan dicocokkan dengan pasangan OD-nya. k6 memilih pasangan ke-`n mod 250`.
Indeks 20 dan 30 menjawab 422 di fase *cold* dan juga di fase *normal*, jadi urutan log gateway menunjuk tepat ke
pasangan OD-nya.

- **Dua lonjakan error, keduanya pada blok yang sama.** Kedua lonjakan (mulai 13.16.18 dan 13.20.36 UTC) terjadi tepat
  saat k6 mengirim 50 pasangan `longer-trips-test-*` (indeks 200–249, 3–8 km) berturut-turut. Lewatan ketiga
  seharusnya dimulai 13.24.37, tetapi uji dihentikan pada 13.24.30.
- **Rute jauh tidak sempat selesai sebelum rute berikutnya datang.** Satu rute jauh tanpa antrean sudah memakan
  2,4–4 detik, sedangkan rute pendek 0,26 detik. Pada 1 req/s, rute jauh menumpuk, dan waktu responsnya naik terus dari
  2 ke 11, 21, 30, sampai 39 detik.
- **Pool habis.** Satu permintaan rute memegang sampai tiga koneksi sekaligus, karena ruas graf, simpul graf, dan bobot
  polusi dibaca paralel. Pool berisi 10 koneksi sudah habis oleh 3–4 rute jauh yang berjalan bersamaan. Permintaan lain,
  termasuk rute pendek, menunggu lebih dari 5 detik lalu dijawab 503.
- **Memori DB yang lebih besar saja tidak cukup.** Bacaan disk Cloud SQL tinggi hanya pada lonjakan pertama (427 op/s).
  Lonjakan kedua tetap terjadi tanpa bacaan disk.

Data yang dibaca per permintaan itu sama untuk semua pengguna. Graf hanya berubah ketika `graph_version` baru
diaktifkan, dan bobot hanya berubah sekali per window (satu jam). Karena itu data ini cocok disimpan di memori.

## 2. Apa yang berubah

| Data | Sebelumnya, per `POST /v1/routes` | Sekarang |
|---|---|---|
| Subgraf jalan (`read_road_graph`, tanpa geometri) | 2 kueri bbox ke `osm.road_edge` dan `osm.road_node` | dipotong dari graf kota di memori, dimuat sekali per `graph_version` (`osm/city_graph.py`) |
| Bobot polusi (`read_pollution_weight`, tanpa *lineage*) | 1 kueri bbox ke `pollution.edge_pollution` | dipotong dari bobot window di memori, dimuat sekali per window (`pollution/window_cache.py`) |
| Window terbaru (`latest_complete_window`) | 1 kueri per pemanggilan | dipakai ulang selama `POLLUTION_LATEST_WINDOW_TTL_S` (30 s) |
| `model_metadata` window (`window_model_metadata`) | 1 kueri | sekali per window |
| `model_metadata` per run (`model_metadata_by_id`) | 1 kueri, kena *timeout* 1 s saat DB sibuk | sekali per `metadata_id` (baris `edge_metadata` tidak pernah diubah Data Worker) |
| Versi graf aktif | sudah di-*cache* 60 s | tidak berubah |
| Geometri ruas rute hasil (`read_edge_geometries`) | 1 kueri *primary key* | tidak berubah: hanya ratusan ruas |

Setelah data dimuat, rute yang hangat tidak mengirim kueri ke Cloud SQL sama sekali, kecuali kueri geometri ruas hasil
dan penyegaran TTL.

**Tidak berubah:**
- heatmap (`GET /v1/exposure-surface`);
- `GET /v1/osm/graph` dan `/roads` (dengan geometri);
- `GET /v1/pollution/edge-weights` (dengan *lineage*);
- permintaan untuk window lama yang disebut eksplisit.

Semuanya tetap membaca basis data.

### Hasilnya sama persis dengan pembacaan dari basis data

Jalur memori mengembalikan `RoadGraph` dan `PollutionRead` yang sama dengan jalur basis data:
- **Bbox.** Uji `geom && ST_MakeEnvelope(...)` ditiru oleh `BoxIndex`. PostGIS membandingkan kotak float4 yang
  dibulatkan keluar, inklusif di setiap sisi, dan `BoxIndex` melakukan hal yang sama. Ruas tanpa geometri tidak pernah
  masuk bbox.
- **Validasi ruas.** `osm.graph.edge_reject_reason` dipakai bersama oleh `assemble_road_graph` dan graf kota, sehingga
  jumlah `rejected` per bbox juga sama.
- **Filter bobot.** `graph_version`, `edge_not_in_graph`, dan `not_allowed_for_mode` diterapkan dengan urutan yang
  sama, jadi `excluded_rows` dan median pengisi (`imputed_exposure_index`) tidak berubah.
- **Urutan.** Ruas dan bobot berurutan menurut `edge_id`. Basis data mengembalikan ruas tanpa urutan tertentu.

### Kapan data dimuat dan diganti

- **Saat start-up.** `osm_lifespan` memulai pemuatan graf dan window terbaru di latar belakang. Start-up tidak
  menunggu, dan rute membaca basis data sampai pemuatan selesai.
- **`graph_version` baru.** Diketahui paling lambat `OSM_VERSION_CACHE_TTL_S` (60 s) setelah diaktifkan. Graf lama
  tidak dipakai untuk versi baru: rute membaca basis data sampai versi baru selesai dimuat.
- **Window baru.** Diketahui paling lambat `POLLUTION_LATEST_WINDOW_TTL_S` (30 s) setelah berstatus `complete`.
  Kuncinya `(time_window_start, completed_at)`, jadi window yang ditulis ulang Data Worker juga dimuat ulang. Hanya satu
  window yang disimpan.
- **Pemuatan gagal.** Kegagalan dicatat (`... not loaded into memory ...; requests read the database`) dan dicoba lagi
  paling cepat 60 detik kemudian, bukan pada setiap permintaan.
- **Batas waktu pemuatan.** Setiap pemuatan berjalan dalam satu transaksi *read-only* dengan `statement_timeout` dan
  batas waktu klien sendiri (120 s). Pool tetap memakai 1,5 s untuk kueri seukuran permintaan.
- **Start-up tidak pernah gagal karena pemanasan.** Error apa pun saat memulai pemuatan dicatat sebagai *warning*,
  termasuk error asyncpg yang tidak diterjemahkan, misalnya tabel yang belum dibuat ketika skema sedang dipulihkan.
  Setelah itu rute membaca basis data.

### Jalur cadangan dibatasi (review PR #135)

Selama data belum di memori, rute membaca basis data. Itu jalur yang menghabiskan pool pada uji 1 Desember. Kondisi
ini terjadi:
- **saat *cold start*** (`min-instances=0`), sekitar 15–20 s pemanasan;
- **saat *scale-out*** ke instance kedua di bawah beban;
- **saat ada window baru**, sekali per jam, khusus untuk bobot.

Karena itu pembacaan rute lewat basis data dibatasi oleh satu `RouteFallbackLimit` (`osm/memory_cache.py`) yang
dipakai bersama oleh pembacaan graf dan bobot:
- **Jumlah slot.** Paling banyak `OSM_ROUTE_FALLBACK_MAX_CONCURRENCY` (3) pembacaan berjalan bersamaan. Pembacaan
  subgraf memegang 2 koneksi dan pembacaan bobot 1, jadi paling banyak 6 dari 10 koneksi pool. Sisanya tetap tersedia
  untuk pemuatan cache (2), heatmap (2), dan lainnya.
- **Waktu tunggu.** Pembacaan yang tidak mendapat slot menunggu `OSM_ROUTE_FALLBACK_WAIT_S` (5 s), lalu dijawab 503
  `cache_unavailable` dengan `reason: route_busy`. Pembacaan yang ditolak tidak menyentuh pool.
- **Cek ulang memori.** Setelah mendapat slot, pembacaan memeriksa memori sekali lagi. Kalau data sudah termuat selama
  menunggu, pembacaan itu dilayani dari memori.

## 3. Konfigurasi

| Variabel | Bawaan | Arti |
|---|---|---|
| `OSM_CITY_GRAPH_CACHE` | `true` | Graf kota di memori. `false` = kembali membaca DB per permintaan |
| `OSM_CITY_GRAPH_LOAD_TIMEOUT_S` | `120` | `statement_timeout` dan batas waktu klien untuk pemuatan graf |
| `OSM_ROUTE_FALLBACK_MAX_CONCURRENCY` | `3` | Pembacaan rute lewat DB yang boleh berjalan bersamaan selama data belum di memori |
| `OSM_ROUTE_FALLBACK_WAIT_S` | `5` | Lama menunggu slot sebelum 503 `route_busy` |
| `POLLUTION_ROUTE_CACHE` | `true` | Bobot window terbaru dan `model_metadata` di memori |
| `POLLUTION_LATEST_WINDOW_TTL_S` | `30` | Lama window terbaru dipakai ulang; `0` = tanya DB setiap kali |
| `POLLUTION_WINDOW_LOAD_TIMEOUT_S` | `120` | `statement_timeout` dan batas waktu klien untuk pemuatan window |

`deploy.sh` tidak perlu diubah: bawaannya sudah menyala. Kalau perlu mematikan cache tanpa rollback image, *set*
`OSM_CITY_GRAPH_CACHE=false` dan `POLLUTION_ROUTE_CACHE=false` pada layanan `cache-api`.

## 4. Memori dan waktu

Diukur dengan graf sintetis seukuran Jakarta: 186 ribu simpul, 372 ribu ruas, ditambah satu window berisi 372 ribu
baris. Graf `jakarta-20261005` sendiri berisi 299.067 simpul dan 373.352 ruas.

| | Hasil |
|---|---|
| Memori graf kota | ±100–170 MB (tergantung jumlah simpul) |
| Memori satu window | ±90 MB |
| Membangun graf / window dari baris (di *thread*) | ±11 s / ±6 s |
| Memotong satu permintaan, bbox 2 / 5 / 9 km | graf 1 / 2 / 7 ms, bobot 2 / 3 / 4 ms |

Untuk perbandingan, rute jauh lewat basis data butuh 2,4–4 detik tanpa antrean.

Total sekitar 300–400 MB. Itu muat di `cache-api` GCP yang punya 4 GiB per instance, dan setiap instance memuat salinan
sendiri. `cache-api` berjalan dengan `--no-cpu-throttling` (`scripts/gcp/deploy.sh`), jadi pemuatan di latar belakang
tetap mendapat CPU di luar permintaan. Di platform dengan memori lebih kecil, matikan cache lewat variabel di atas.

**Yang perlu diperhatikan di log `cache-api`:**
- `city graph <versi>: N nodes, M edges` dan `city graph <versi> loaded into memory in X s (process RSS N MB)`;
- `window weights <window>: N rows` dan `window weights (...) loaded into memory in X s (process RSS N MB)`;
- `... not loaded into memory (...); requests read the database`, yang menandakan pemuatan gagal.

Angka memori di atas berasal dari graf sintetis. Data asli bisa lebih besar, misalnya karena `tags` simpul, dan saat
pemuatan ulang objek lama, *record* asyncpg, dan objek baru hidup bersamaan. Setelah *deploy*, cek angka RSS di log
dan metrik memori Cloud Run `cache-api`.

**GIL.** `CityGraph.build` (±11 s) dan `WindowWeights` (±6 s, sekali per jam per instance) berjalan di *thread*, tetapi
berupa loop Python murni. Keduanya tetap memperebutkan GIL dengan *event loop*, sehingga latensi permintaan lain bisa
naik selama pembangunan. Uji ulang perlu mengukur p95 pada menit setelah window baru selesai ditulis dan saat instance
baru bangun.

**Urutan ruas.** Jalur memori mengembalikan ruas urut `edge_id`, sedangkan urutan dari basis data tidak tentu. Kalau
solver memecah biaya seri menurut urutan, rute dengan biaya yang sama bisa berbeda antara kedua jalur. Ini bukan
regresi, karena urutan dari basis data sendiri sudah tidak tentu.

## 5. Infrastruktur: Cloud SQL `db-custom-1-3840`

Pada 2 Desember 2026, sekitar 01.43–01.51 UTC, Cloud SQL `sippolusi-db` dinaikkan dari `db-g1-small` (CPU bersama,
1,7 GB) ke `db-custom-1-3840` (1 vCPU khusus, 3,75 GB), dan Query Insights dinyalakan. Detailnya ada di `CHANGELOG.md`.
Langkah ini menjadi cadangan untuk kueri yang tetap membaca basis data: heatmap, pemuatan cache, Data Worker, dan rute
selama cache belum dimuat. Perbaikan utamanya tetap ada di aplikasi (bagian 2).

## 6. Verifikasi

- **Unit test.**
  - `osm/tests/test_city_graph.py`: 10 kombinasi bbox × moda dibandingkan dengan `assemble_road_graph` atas baris yang
    akan dikembalikan basis data, termasuk ruas yang ditolak, simpul tanpa lokasi, dan ruas tanpa geometri. Juga
    menguji pembulatan float4, fallback ke DB saat cache belum dimuat, pergantian versi, dan *retry* setelah gagal.
  - `pollution/tests/test_window_cache.py`: 36 kombinasi bbox × versi × moda dibandingkan dengan logika filter
    `read_pollution_weight`. Juga menguji window yang ditulis ulang, TTL window terbaru, dan `model_metadata`.
- **PostGIS sungguhan.** `pollution/tests/test_cache_flow.py::test_route_memory_cache_reads_what_the_database_reads`
  (`-m cacheflow`, job *regression* CI) membandingkan jalur memori dan jalur basis data untuk lima bbox, termasuk bbox
  yang sisinya tepat di garis grid. Tes ini juga memeriksa window yang ditulis ulang. Hasilnya lulus di PostGIS
  18-3.6 lokal (`src/backend/testdb`).
- **Belum dilakukan.** Uji beban ulang #111 (fase *cold*, *normal*, *peak*, dan *stress*) dijalankan setelah perubahan
  ini ter-*deploy*. Fase *cold* sebaiknya didahului 15–20 menit tanpa lalu lintas, agar waktu muat cache ikut terukur.
  Uji ulang itu mengukur **dua perubahan sekaligus**, yaitu cache ini dan Cloud SQL `db-custom-1-3840`. Laporannya
  perlu menyebutkan bahwa pengaruh keduanya tidak dapat dipisahkan.

## 7. Belum termasuk

- **Slot konkurensi untuk rute jauh.** Tujuannya agar beberapa rute jauh tidak menghabiskan CPU dan memperlambat rute
  pendek. Bebannya kini pindah dari basis data ke CPU `cache-api` (A\* pada subgraf besar). Diputuskan setelah uji
  beban ulang.
- **Urutan pasangan OD di `tests/load/route_load.js`.** Lima puluh rute jauh berturut-turut adalah kasus terburuk.
  Fase *normal* dan *peak* sebaiknya memakai urutan acak, dengan satu skenario semburan terpisah.
