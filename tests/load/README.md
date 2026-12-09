# Uji beban dan uji tekanan (issue #111)

Uji `POST /v1/routes` lewat API Gateway GCP dengan penyedia rute **weighted A\*** (`ROUTE_SOLVER_PROVIDER=weighted`,
yang akan menjadi bawaan; setiap hasil mencatat penyedia yang menjawab), mengikuti Dokumen Desain subbab 5.5 ("Spesifikasi Load Testing" dan
"Spesifikasi Stress Testing") dengan ambang EDO-02 (p95 < 1 menit) dan EDO-03 (tingkat error < 1 %).

| Berkas | Isi |
|---|---|
| `build_od_pairs.py`, `od_pairs_eai04.json` | 250 pasangan asal–tujuan set uji EAI-04 (`docs/experiments/TI-AI-11/morl-comparison/scenario_od_pairs.json`) dengan koordinat dari graf `jakarta-20261005` |
| `route_load.js` | skrip k6: laju kedatangan konstan (model terbuka), satu permintaan rute per iterasi, moda `bike`, alpha bergilir 0–1 |
| `run_load.py` | menjalankan fase-fase berurutan dengan k6 di Docker, menghentikan uji tekanan pada kondisi berhenti desain, lalu menyusun laporan (sisi klien, durasi di log gateway, dan metrik Cloud Run serta Cloud SQL) |
| `results/<waktu>/` | satu baris JSON per permintaan (`*.jsonl.gz`), `report.json`, dan `report.md` |

## Menjalankan

Butuh Docker dan `gcloud` yang sudah masuk (untuk token dan metrik sisi server).

```bash
PROXY_TOKEN="$(gcloud secrets versions access latest --secret=gateway-proxy-token --project=sippolusi)" python3 tests/load/run_load.py run
```

```bash
python3 tests/load/run_load.py analyze tests/load/results/<waktu>
```

```bash
python3 tests/load/run_load.py smoke
```

Total sekitar 30 menit. `run` menolak mulai bila rentangnya menyentuh menit 15–30 (siklus Data Worker), kecuali
dengan `--allow-overlap`. `smoke` mengirim 3 permintaan biasa dari mesin ini, tanpa token.

## Profil

| Fase | Laju | Durasi | Tujuan |
|---|---|---|---|
| `cold` | 1 req/s | 1 menit | langsung setelah layanan diam, tanpa pemanasan: kontras efek *warm-up* |
| `normal` | 1 req/s (3.600 rute/jam) | 10 menit | beban normal |
| `peak-1…8` | 2 req/s (7.200 rute/jam), ×1,5 per tahap | 2 menit per tahap | beban puncak, dinaikkan sampai kondisi berhenti (sistem gagal) |

Profil ini berlaku sejak uji 2 Desember 2026 (laporan versi 2). Uji 1 Desember (versi 1) memakai `normal` dan `peak`
masing-masing ≥ 1.000 permintaan (1 dan 2 req/s), lalu `stress-1…6` mulai 3 req/s; alatnya ada di commit `fb1333d`.

| Versi | Tanggal | Laporan | Hasil |
|---|---|---|---|
| 1 | 1 Desember 2026 | [`docs/devops/load-stress-test-111.md`](../../docs/devops/load-stress-test-111.md) | [`results/20261201T131145Z/`](results/20261201T131145Z) |
| 2 | 2 Desember 2026 | [`docs/devops/load-stress-test-111-v2.md`](../../docs/devops/load-stress-test-111-v2.md) | [`results/20261202T033013Z/`](results/20261202T033013Z) |

**Urutan dan preferensi.** Sejak revisi review PR #134, pasangan diacak dengan *seed* tetap (`PAIR_ORDER=shuffled`,
`PAIR_SEED=111`), sehingga rute jauh (`longer-trips`, 3–8 km) tersebar dan tidak datang sebagai blok 50 permintaan;
`PAIR_ORDER=file` memakai urutan file seperti uji versi 1 dan 2. Alpha digeser setiap putaran 250 permintaan, sehingga setiap pasangan
bertemu kelima alpha setelah 1.250 permintaan **dalam satu fase**; nomor permintaan dimulai dari nol di setiap fase, jadi
fase `normal` (±600 permintaan) memberi setiap pasangan 2–3 alpha. Uji berhenti setelah `normal` bila fase itu sudah gagal, dan tahap `peak` tidak dimulai bila
bisa menyentuh menit 15–30. Jumlah permintaan yang tidak sempat dikirim k6 tersimpan di `<fase>.meta.json`
(`dropped_iterations`).

Permintaan yang masih berjalan saat sebuah tahap berakhir diberi waktu 75 detik untuk selesai (`gracefulStop` di
`route_load.js`), lebih lama dari *timeout* 70 detik. Dengan bawaan k6 (30 detik), permintaan lambat yang sebenarnya
berhasil terpotong dan tercatat sebagai *timeout*.

Dokumen Desain tidak menetapkan angka laju untuk beban normal dan puncak. Laju di atas adalah asumsi yang dijelaskan
di laporan uji, dibatasi juga oleh waktu uji (≤ 1 jam).

**Klien.** Setiap permintaan adalah klien tersendiri (`X-Sippolusi-Client-IP` dari 198.18.0.0/15, rentang RFC 2544
untuk *benchmark*, bersama `gateway-proxy-token`), seperti frontend meneruskan browser yang berbeda. Tanpa itu, satu
mesin dibatasi 20 rute per menit oleh gateway dan uji hanya mengukur *rate limiter*. Token hanya dibaca dari variabel
lingkungan `PROXY_TOKEN` dan tidak pernah ditulis atau dicetak. Perlu gateway dengan PR #131.

**Penghitungan.** Respons 400, 422, dan 429 dikeluarkan dari waktu respons, karena tidak mencapai jalur pemrosesan rute
(desain 5.5). Respons *fallback* (`route_source: baseline`), 5xx, dan *timeout* klien (70 detik) tetap dihitung.
Tingkat error adalah proporsi 5xx dan *timeout* terhadap semua permintaan. Waktu respons diukur di klien (termasuk
jaringan dari mesin penguji) dan dibandingkan dengan `duration_s` di log gateway (waktu sejak permintaan diterima
gateway, seperti definisi EDO-02).
