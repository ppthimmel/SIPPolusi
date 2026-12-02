# Manifest rilis final (TI-DO-10)

Keadaan yang dibekukan pada **1 Desember 2026, 08.51 UTC**, proyek GCP
`sippolusi` (nomor 87531247158), region `asia-southeast2`. Setiap versi di bawah dapat dipetakan ke commit atau
artefaknya; digest dan konfigurasi lengkapnya ada di [`config-snapshot.json`](config-snapshot.json). Snapshot itu
menggambarkan keadaan terkini (`generated_at`). Perubahan sesudah 08.51 UTC ada di bagian "Setelah pembekuan"
[CHANGELOG](../../../CHANGELOG.md): sampai saat ini nama kolom `volume_mounts` (09.16) dan tier Cloud SQL
`db-g1-small` (10.31).

> **Sebagian sudah usang (2 Desember 2026).** Tier Cloud SQL kini `db-custom-1-3840`, dan Query Insights menyala
> (01.43–01.51 UTC, CHANGELOG). Rute dilayani dari data di memori Cache API: lihat
> [`../route-memory-cache.md`](../route-memory-cache.md). Daftar di atas dan baris "Basis data" di bawah mencatat
> keadaan sebelum itu.

**Commit yang berjalan.** Image aplikasi dibangun CI dari commit `61d63e97c471` (merge PR #128) dan diberi tag SHA
lengkapnya. Kepala `dev` saat pembekuan adalah `349f163` (merge PR #129). Selisih keduanya hanya `scripts/gcp/` dan
dokumentasi, tanpa kode aplikasi (`git diff --stat 61d63e9 349f163 -- . ':!docs' ':!scripts/gcp' ':!*.md'` kosong):
konfigurasi dari #129 sudah diterapkan manual pada 1 Desember, dan *deploy* CI untuk `349f163` gagal saat build image
frontend, karena Dockerfile-nya mengabaikan `package-lock.json` (lihat [CHANGELOG](../../../CHANGELOG.md), isu
terbuka 3). Image observability dibangun manual dari commit
`45e7592bf2ed` (26 November, PR #116).

## Layanan dan job

Image: `asia-southeast2-docker.pkg.dev/sippolusi/sippolusi/<nama>:<tag>`.

| Komponen | Sumber daya | Image (tag) | Digest | Revisi | Ukuran, skala | Akses |
|---|---|---|---|---|---|---|
| Frontend | Cloud Run `frontend` | `frontend:61d63e97c471…` | `sha256:6f7f8208c70e…` | `frontend-00017-swj` | 1 vCPU, 256 MiB, 0–2 | publik |
| API Gateway (NGINX) | Cloud Run `gateway` | `gateway:61d63e97c471…` | `sha256:04ba4438d938…` | `gateway-00018-266` | 1 vCPU, 256 MiB, 0–2 | publik |
| Cache API (rute, heatmap, geocoding, Route Model di dalam proses) | Cloud Run `cache-api` | `cache-api:61d63e97c471…` | `sha256:fabd6e6f9ce8…` | `cache-api-00023-8ns` | 2 vCPU, 4 GiB, 0–2, CPU selalu dialokasikan | internal |
| Model Registry (MLflow) | Cloud Run `model-registry` | `model-registry:61d63e97c471…` | `sha256:401632505396…` | `model-registry-00017-q88` | 1 vCPU, 1 GiB, 0–1 | internal |
| Data Worker (siklus per jam) | Cloud Run Job `data-worker`, Cloud Scheduler `data-worker-hourly` (`15 * * * *` UTC) | `data-worker:61d63e97c471…` | `sha256:9b8c0ddb4ff7…` | — | 2 vCPU, 4 GiB, timeout 3000 s, tanpa retry | — |
| Registrasi model (TI-DO-10b) | Cloud Run Job `model-register` (manual) | `data-worker:61d63e97c471…` | `sha256:9b8c0ddb4ff7…` | — | 1 vCPU, 2 GiB | — |
| Seed graf jalan | Cloud Run Job `seed-graph` (manual, sekali) | `data-worker:latest` | `sha256:9b8c0ddb4ff7…` | — | 2 vCPU, 8 GiB | — |
| Pengemasan model rute | Cloud Run Job `package-route` (manual, sekali) | `cache-api:latest` | `sha256:fabd6e6f9ce8…` | — | 2 vCPU, 4 GiB | — |
| Grafana | Cloud Run `observability` | `grafana:45e7592bf2ed` | `sha256:96c6615fb17d…` | `observability-00010-jxq` | 1 vCPU, 512 MiB, 0–1, per request | publik, wajib login |
| Pushgateway | Cloud Run `pushgateway` | `pushgateway:45e7592bf2ed` | `sha256:6438e857fec5…` | `pushgateway-00007-7fl` | 1 vCPU, 128 MiB, 0–1 | internal |
| Prometheus, Alertmanager, stackdriver_exporter, blackbox_exporter | VM `observability-vm` (e2-small, `cos-stable-121-18867-652-94`, disk 10 GB standard, IP internal 10.184.0.2, tanpa IP publik) | `prometheus:45e7592bf2ed`, `alertmanager:45e7592bf2ed`, `prom/blackbox-exporter:v0.29.0`, `prometheuscommunity/stackdriver-exporter:v0.19.0` | — | *startup script* sha256 `0b8f060a840c…` = `scripts/gcp/observability-vm/startup.sh` @ `349f163` | | VPC saja |

`seed-graph` dan `package-route` memakai `:latest`, yang dipindahkan `scripts/gcp/retag-latest.sh` setelah setiap
*deploy* berhasil; digest di atas adalah tujuan `:latest` saat pembekuan.

## Model

`package_sha256` adalah SHA-256 berkas `package.json` paket (dihitung ulang dari berkas di
`gs://sippolusi-mlflow-87531247158/artifacts/incoming/…`, cocok dengan yang dilaporkan layanan).

| Peran | Model terdaftar (MLflow) | Versi paket | `package_sha256` | Kontrak data | Dipakai di produksi |
|---|---|---|---|---|---|
| Route Model | `morl-route-policy` v1, alias `candidate` dan `production` | `20261102T145533Z-multi-policy-bike-v1-201e7d41` | `7774d98c5939af17c425960378dee513116f4454b4f4f918989496e8331b38d0` | 1.1.0, `feature_version ego-3`, graf `jakarta-20261005` | ya: log Cache API `route_model_load outcome=ok model=morl-route-policy:1` (1 Desember) |
| NO₂ | `spatial-downscaling-no2` v2 (XGBoost + koreksi IDW), alias `candidate` dan `production` sejak 28 November | `ds-v0.4.0-9734d6e298ef` | `939f2ddfe7cc76e9dd85f0cb28891ea1e4d31a1670888347d6ec56ec30c1a71d` | 1.1.0, `ds-v0.4.0` | ya: `SPATIAL_NO2_VERSION=production`; siklus 08.15 UTC 1 Desember `model_version spatial-downscaling-no2:2`, sumber `idw_xgboost_residual` |
| PM2.5 | metode di dalam Data Worker: IDW p=1 seluruh stasiun (PR #123) | `idw-p1-k0` | — (tanpa paket) | — | ya: `SPATIAL_PM25_VERSION=idw-p1-k0`; siklus yang sama, sumber `idw_p1_all` |
| PM2.5 (cadangan terdaftar) | `spatial-downscaling-pm25` v1 (ST-GNN), alias `candidate` dan `production` (per `gcp-deployment-status.md`, 28 November) | `ds-v0.3.0-723c4558fd2f` | `ce84b2d71956041606af855908931179922153240965e6d5b664633dc2a493ab` | 1.0.0, `ds-v0.3.0` | tidak (dipilih kembali dengan `SPATIAL_PM25_VERSION=production`) |
| NO₂ (versi sebelumnya) | `spatial-downscaling-no2` v1 (LightGBM) | `ds-v0.3.0-f658e5d2feb9` | `99ab5fcedd1752c0e33067792173c264e0bf145266ce403852b611d8c0048c52` | 1.1.0, `ds-v0.3.0` | tidak (*rollback*: pindahkan alias `production` ke v1) |

Confidence: berbasis galat LOSO (PR #123/#125), tabel `src/data_worker/spatial_model/configs/confidence.json` @
`349f163`, ambang provisional.

## Data

| Item | Versi / lokasi |
|---|---|
| Graf jalan | `jakarta-20261005` (299.067 simpul, 373.352 ruas), dari `gs://sippolusi-seed-87531247158` lewat job `seed-graph` |
| Set rute TI-AI-09 | `gs://sippolusi-seed-87531247158` (masukan `package-route`) |
| Dataset fitur | `ds-v0.4.0` (NO₂), `ds-v0.3.0` (PM2.5 cadangan), PR #110 |
| Basis data | Cloud SQL `sippolusi-db`: PostgreSQL 18 + PostGIS, `db-f1-micro` saat pembekuan, `db-g1-small` sejak 10.31 UTC (CHANGELOG), *(usang: `db-custom-1-3840` sejak 2 Desember 2026, 01.46 UTC, lihat CHANGELOG)* 10 GB SSD, IP privat saja. Skema `osm`, `pollution`, `ground_truth` (Data Worker) dan basis data MLflow (secret `mlflow-backend-store-uri`) |
| Cache polusi | ditulis Data Worker per jam sejak 17 November 2026, 05.00 UTC; dapat dibangun ulang dari sumber |

## Konfigurasi

| Item | Sumber yang dibekukan |
|---|---|
| Layanan, job, VM, jaringan | `scripts/gcp/deploy.sh` @ `349f163`; keadaan terbaca di `config-snapshot.json` |
| Secret yang dibutuhkan (nama saja) | [`secrets.template.md`](secrets.template.md) |
| NGINX | `src/gateway/nginx.conf`, `src/gateway/templates/default.conf.template` @ `61d63e9` (dalam image `gateway`): batas 20 rute/menit, 60 heatmap/menit, 60 geocoding/menit per klien |
| Observability | `src/observability/` @ `45e7592bf2ed` (image), aturan alert `prometheus/rules/sippolusi.rules.yml` (16 alert, 12 aturan rekaman) |
| CI/CD | `.github/workflows/ci.yml`, `deploy-gcp.yml` @ `349f163`; Workload Identity `github/sippolusi-dev` hanya menerima `deploy-gcp.yml` di `refs/heads/dev` |
| Frontend build | `VITE_GPS_SPOOF=on` (sementara untuk evaluasi, `deploy-gcp.yml`) |

## Log dan bukti

| Artefak | Lokasi dan retensi |
|---|---|
| Log layanan, job, dan VM | Cloud Logging, *bucket* `_Default`, retensi 30 hari. Data Worker menulis JSON (`LOG_FORMAT=json`) |
| Metrik berbasis log | `sippolusi_gateway_route_latency`, `sippolusi_route_inference` (`scripts/gcp/monitoring/`) |
| Riwayat siklus Data Worker | tabel `worker.cycle_run` di Cloud SQL (tanpa batas waktu) |
| Metrik | Prometheus di disk VM, retensi 15 hari / 2 GB |
| Bukti verifikasi tiket | `docs/devops/verification-*.md`, `docs/ti-se-*/`, `docs/experiments/` |
