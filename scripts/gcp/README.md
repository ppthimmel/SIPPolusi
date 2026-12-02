# SIPPolusi di Google Cloud (project `sippolusi`, region `asia-southeast2`)

Deployment kedua di samping Railway *development*, dibuat 17 November 2026 dari cabang `TI-DO-10b`. Basis data
mulai kosong: graf jalan di-*seed* dari repositori, *cache* polusi diisi Data Worker, dan model rute didaftarkan ulang
dari set TI-AI-09 yang di-commit. Model spasial terdaftar dan `production`: PM2.5 `spatial-downscaling-pm25:1` (ST-GNN,
ds-v0.3.0, sejak 19 November 2026) dan NO₂ `spatial-downscaling-no2:2` (XGBoost + koreksi IDW, ds-v0.4.0, sejak
28 November 2026; sebelumnya versi 1, LightGBM ds-v0.3.0, sejak 19 November 2026).

## Alamat

| Layanan | Jenis | Akses | URL |
|---|---|---|---|
| `frontend` | Cloud Run | publik | https://frontend-87531247158.asia-southeast2.run.app |
| `gateway` (NGINX) | Cloud Run | publik | https://gateway-87531247158.asia-southeast2.run.app |
| `cache-api` | Cloud Run | **internal** | https://cache-api-87531247158.asia-southeast2.run.app |
| `model-registry` (MLflow) | Cloud Run | **internal** (tanpa autentikasi; jangan dibuka) | https://model-registry-87531247158.asia-southeast2.run.app |
| `data-worker` | Cloud Run Job | Cloud Scheduler `data-worker-hourly`, `15 * * * *` UTC | |
| `model-register` | Cloud Run Job | manual (TI-DO-10b) | |
| `model-training` | Cloud Run Job | Cloud Scheduler `model-training-monthly`, `40 19 1 * *` UTC (tanggal 2, 02.40 WIB), **dibuat PAUSED**; sampai alias `candidate` saja | |
| `seed-graph`, `package-route` | Cloud Run Job | manual, sekali | `scripts/gcp/jobs/*.yaml` |
| `sippolusi-db` | Cloud SQL PostgreSQL 18 + PostGIS, `db-g1-small` (sejak 1 Desember 2026; sebelumnya `db-f1-micro`), IP privat saja | | |
| `sippolusi-mlflow-87531247158` | Cloud Storage | privat | artefak MLflow (`artifacts/`) |
| `sippolusi-seed-87531247158` | Cloud Storage | privat | graf jalan, set rute, skrip seed |
| `observability` | Cloud Run (Grafana), per request, min 0 | publik (Grafana, login `admin`) | https://observability-87531247158.asia-southeast2.run.app |
| `observability-vm` | Compute Engine e2-small, Container-Optimized OS: Prometheus, Alertmanager, *exporter* | hanya VPC, tanpa IP publik | IP internal `observability-vm-ip` |
| `pushgateway` | Cloud Run, per request, min 0 | **internal** | https://pushgateway-87531247158.asia-southeast2.run.app |

`/healthz` gateway tidak dapat dipanggil di Cloud Run (jalur berakhiran `z` dicadangkan Google). Gunakan
`/gateway-health`, misalnya `python scripts/smoke_test.py --gateway <url> --health-path /gateway-health`.

## Jaringan

- Layanan **internal** hanya menerima lalu lintas dari VPC `default` (dan dari Cloud Run lain lewat VPC). Dari internet
  jawabannya 404.
- Pemanggil memakai *Direct VPC egress* (`--vpc-egress=private-ranges-only`) ke subnet `default`. Cloud SQL dijangkau
  lewat IP privat (VPC peering `sippolusi-psa-range`).
- Zona DNS privat `run-app-private` mengarahkan `*.run.app` ke `private.googleapis.com` (199.36.153.8/30), sehingga
  panggilan ke URL layanan internal lewat VPC dan diterima oleh *ingress internal*.

## Deploy otomatis (CI/CD)

Setiap *push* ke `dev` yang lulus `ci-passed` menjalankan `.github/workflows/deploy-gcp.yml`: membangun lima image
bertag SHA commit, menjalankan `scripts/gcp/deploy.sh all`, *smoke test* lewat gateway, lalu memindahkan tag `:latest`
ke image yang baru lulus itu (`scripts/gcp/retag-latest.sh`).

- **Commit lama tidak menimpa yang baru.** Tepat sebelum *deploy*, workflow memeriksa bahwa commit-nya masih ujung `dev`.
  Bila tidak, *deploy* dilewati dan *run* commit yang lebih baru yang men-*deploy*.
- **Jalankan manual** (Actions > Deploy to GCP > Run workflow, cabang `dev`) ditolak bila `ci-passed` tidak berhasil untuk
  commit itu.
- **Job sekali jalan** (`scripts/gcp/jobs/*.yaml`) memakai `:latest`, yaitu image terakhir yang lulus *deploy*. Cloud Run
  mengunci image saat `gcloud run jobs replace`, jadi jalankan `replace` lagi sebelum `execute` untuk memakai image baru.

GitHub masuk ke GCP tanpa kunci lewat *Workload Identity Federation*: pool `github`, provider `sippolusi-dev`, yang hanya
menerima workflow `deploy-gcp.yml` dari repositori ini (`repository_id` 1386978923) pada `refs/heads/dev`. Syaratnya
tersimpan di `scripts/gcp/wif-provider.yaml`; setelah berkas itu berubah, terapkan dengan:

```bash
gcloud iam workload-identity-pools providers update-oidc sippolusi-dev --project sippolusi --location global \
  --workload-identity-pool github --flags-file scripts/gcp/wif-provider.yaml
```

Akun `sippolusi-deployer` memegang `roles/run.admin`, `roles/compute.networkViewer`, `roles/artifactregistry.writer` pada
repositori image, dan `roles/iam.serviceAccountUser` pada `sippolusi-app` dan `sippolusi-registry`. Tidak ada rahasia di
GitHub.

## Rahasia dan akun layanan

- Secret Manager: `database-url`, `mlflow-backend-store-uri`. Kata sandi dibuat acak saat penyiapan dan tidak pernah
  ditulis ke repositori atau *chat*.
- Secret Manager: `earthdata-token`, token Earthdata Login untuk VIIRS VNP46A2 (`EARTHDATA_TOKEN` pada Data Worker).
  Token berlaku 60 hari. Perpanjang dengan menambah versi baru, tanpa *deploy* ulang (job memakai `:latest`):
  `printf '%s' "$TOKEN" | gcloud secrets versions add earthdata-token --project=sippolusi --data-file=-`.
  Bila token kedaluwarsa, sumber VIIRS (diperiksa sekali sehari) gagal, sehingga siklus itu tercatat `failed` dan
  eksekusi job keluar dengan galat, walaupun langkah lain tetap berjalan dan estimasi tetap ditulis.
- `sippolusi-registry`: menulis/membaca *bucket* MLflow (satu-satunya yang memegang akses ke artefak, seperti di Railway).
- `sippolusi-app`: Cache API, gateway, frontend, Data Worker, `model-register`. Tanpa akses ke *bucket*.
- `sippolusi-tools`: *job* seed dan pengemasan, serta pemicu Cloud Scheduler.
- `sippolusi-observability`: layanan `observability` dan `pushgateway` serta VM `observability-vm`;
  `roles/monitoring.viewer` untuk membaca metrik Cloud Monitoring, `roles/artifactregistry.reader` (repositori
  `sippolusi`) untuk menarik *image*, `roles/logging.logWriter` dan `roles/monitoring.metricWriter` untuk agen VM, akses ke secret `grafana-admin-password` (dibuat acak oleh `deploy.sh observability-setup`; baca
  dengan `gcloud secrets versions access latest --secret=grafana-admin-password`) dan, bila ada, `alertmanager-config`
  dan `alertmanager-smtp-password`.

## Pembekuan konfigurasi (TI-DO-10)

Keadaan yang dibekukan 1 Desember 2026 dan aturan perubahannya: [`docs/devops/freeze/`](../../docs/devops/freeze/README.md).
Bandingkan GCP dengan snapshot: `python3 scripts/gcp/config_snapshot.py --check docs/devops/freeze/config-snapshot.json`.
Pemulihan dan *rollback*: [`docs/devops/recovery-runbook.md`](../../docs/devops/recovery-runbook.md).

## Perintah

```bash
# image (satu per layanan): context = folder layanan
gcloud builds submit src/data_worker --config scripts/gcp/cloudbuild.yaml --region asia-southeast2 \
  --substitutions _IMAGE=data-worker
# deploy / update layanan dan job
scripts/gcp/deploy.sh <registry|cache-api|gateway|frontend|data-worker|model-register|all>
# job sekali jalan
gcloud run jobs replace scripts/gcp/jobs/seed-graph.yaml --region asia-southeast2
gcloud run jobs execute seed-graph --region asia-southeast2 --wait
```

### Observability (issue #112)

Tidak termasuk `all` dan tidak dijalankan CI. Prometheus, Alertmanager, dan kedua *exporter* berjalan di VM
`observability-vm` (`scripts/gcp/observability-vm/startup.sh`, dijalankan setiap *boot*); Grafana dan Pushgateway di
Cloud Run, per request dan berskala ke nol. Rinciannya, termasuk biaya, di
[`docs/devops/observability-gcp.md`](../../docs/devops/observability-gcp.md).

`observability-setup` idempoten dan membuat IP internal VM (`observability-vm-ip`), Cloud NAT, subnet Grafana
`observability-grafana` (10.93.0.0/26), serta aturan *firewall* `sippolusi-observability-allow-grafana` (sumber subnet
itu) dan `sippolusi-observability-deny-internal`. Setiap proyek harus menjalankannya ulang sekali setelah PR #129,
termasuk yang menjalankannya dari #128 pada 1 Desember 2026 (aturan *allow* versi itu memakai *network tag* dan
subnet Grafana belum ada), sebelum `deploy.sh observability`; tanpa itu `deploy.sh grafana` gagal karena subnet atau IP
internal VM belum ada.

Image diberi tag commit asalnya, sehingga revisi yang berjalan dapat ditelusuri ke kode; `deploy.sh observability`
menolak berjalan tanpa `OBS_IMAGE_TAG`. Jalankan dari *working tree* yang bersih pada commit yang sudah di-*push*.

```bash
TAG=$(git rev-parse --short=12 HEAD)
for img in prometheus alertmanager pushgateway grafana; do
  gcloud builds submit src/observability/$img --config scripts/gcp/cloudbuild.yaml --region asia-southeast2 \
    --substitutions _IMAGE=$img,_TAG=$TAG
done
scripts/gcp/deploy.sh observability-setup         # oleh admin: akun layanan, secret, metrik log, IP VM, Cloud NAT, firewall
OBS_IMAGE_TAG=$TAG scripts/gcp/deploy.sh observability             # pushgateway + VM + Grafana
OBS_IMAGE_TAG=$TAG scripts/gcp/deploy.sh observability-vm          # hanya VM: tulis metadata, stop lalu start
CACHE_API_SCRAPE=1 OBS_IMAGE_TAG=$TAG scripts/gcp/deploy.sh observability-vm   # hanya selama uji beban (#111)
```

**Notifikasi email (Gmail).** Kata sandi SMTP tidak pernah masuk ke berkas konfigurasi atau repositori:

1. Buat *app password* untuk akun Gmail pengirim (Google Account > Security > 2-Step Verification > App passwords).
2. Simpan sebagai secret tanpa menampilkan atau menulisnya ke berkas (Git Bash; tempel 16 hurufnya tanpa spasi, lalu
   Enter): `read -rs P && printf '%s' "$P" | gcloud secrets create alertmanager-smtp-password --data-file=- && unset P`
   (mengganti: `gcloud secrets versions add alertmanager-smtp-password --data-file=-`).
3. Salin `src/observability/alertmanager/alertmanager.example.yml`, isi alamat pengirim dan penerima, lalu
   `gcloud secrets create alertmanager-config --data-file=<berkas>` dan hapus salinannya.
4. `scripts/gcp/deploy.sh observability-setup` (akses secret) lalu `OBS_IMAGE_TAG=<tag> scripts/gcp/deploy.sh observability-vm`
   (VM membaca secret saat *boot*).

Tanpa `alertmanager-config` alert hanya tampil di Grafana.

### Mendaftarkan model (TI-DO-10b)

1. Unggah folder paket ke `gs://sippolusi-mlflow-87531247158/artifacts/incoming/<...>/`.
2. `gcloud run jobs execute model-register --region asia-southeast2 --update-env-vars REGISTER_PREFIX=incoming/<...>/ --wait`
3. Promosi (keputusan tim): `... --update-env-vars PROMOTE=<pm25|no2|route>:<versi>`.

Variabel `--update-env-vars` hanya berlaku untuk eksekusi itu, jadi tidak ada nilai yang tertinggal.

### Pelatihan terjadwal NO2

Job `model-training` (`scripts/gcp/jobs/model-training.yaml`, image `data-worker`, perintah
`python -m spatial_model.pipeline run`) memperpanjang dataset dengan data GCP terbaru, membangun snapshot `ds-auto-*`,
melatih ulang XGBoost + koreksi IDW, mengevaluasi dengan LOSO terhadap IDW p=1 seluruh stasiun, dan bila lolos gerbang
G1–G4 mendaftarkan model dengan alias **`candidate`**. Job ini **tidak pernah memindahkan `production`**; promosi tetap
keputusan tim. Alur S0–S12, gerbang, dan format laporan: [`spatial_model/README.md`](../../src/data_worker/spatial_model/README.md#pelatihan-terjadwal).
Tidak termasuk `all`: di-*deploy* dengan tangan, dan jadwalnya dibuat dalam keadaan jeda.

Pemasangan (sekali, setelah image dengan kode ini di-*deploy* dari `dev`):

```bash
scripts/gcp/deploy.sh model-training            # gcloud run jobs replace; ulangi setelah image baru (:latest terkunci saat replace)
gcloud run jobs add-iam-policy-binding model-training --region asia-southeast2   --member=serviceAccount:sippolusi-tools@sippolusi.iam.gserviceaccount.com --role=roles/run.invoker
gcloud scheduler jobs create http model-training-monthly --location asia-southeast2   --schedule="40 19 1 * *" --time-zone="Etc/UTC" --attempt-deadline=180s --http-method=POST   --uri="https://run.googleapis.com/v2/projects/sippolusi/locations/asia-southeast2/jobs/model-training:run"   --oauth-service-account-email=sippolusi-tools@sippolusi.iam.gserviceaccount.com
gcloud scheduler jobs pause model-training-monthly --location asia-southeast2    # langsung dijeda
```

Menit `:40` pada tanggal 1 (19.40 UTC) menghindari siklus Data Worker (menit `:15`). Jadwal baru diaktifkan setelah
#33 selesai dan laporan final dikumpulkan (`resume` di tabel bawah).

| Aksi | Perintah |
|---|---|
| Jalankan manual | `gcloud run jobs execute model-training --region asia-southeast2` |
| Uji tanpa registrasi | `gcloud run jobs execute model-training --region asia-southeast2 --args=-m,spatial_model.pipeline,run,--root,/bucket/training,--dry-run` |
| Uji dengan blok pendek | tambahkan `--test-days,3,--val-days,2,--min-train-days,5` ke argumen di atas |
| Lihat hasil | `gs://sippolusi-seed-87531247158/training/runs/<run_id>/report.md` (dan `report.json`) |
| Promosi kandidat (keputusan tim) | `gcloud run jobs execute model-register --region asia-southeast2 --update-env-vars PROMOTE=no2:<versi>` |
| Kembali ke versi sebelumnya | `gcloud run jobs execute model-register --region asia-southeast2 --args=-m,spatial_model.training,promote,no2,<versi lama> --wait` |
| Jeda atau aktifkan jadwal | `gcloud scheduler jobs pause\|resume model-training-monthly --location asia-southeast2` |

Prosedur kembali ke versi lama diturunkan dari `spatial_model/artifacts/registry.py::promote`: ia memberi alias
`production` ke versi terdaftar mana pun setelah memverifikasi dan memuat modelnya, tanpa syarat `candidate`. Jangan
memakai `PROMOTE=` untuk itu: `promote_candidate` hanya menerima versi yang sedang menjadi `candidate`, dan
`REGISTER_PREFIX` untuk paket yang sudah terdaftar tidak mengubah alias (`already_registered`). Prosedur ini belum
dieksekusi di GCP.

Sebelum promosi, tim membandingkan `report.md` kandidat dengan laporan versi `production` (dataset berbeda, jadi angka
tidak setara langsung; yang dibandingkan adalah selisih masing-masing terhadap IDW pada dataset-nya).

Masukan opsional di `gs://sippolusi-seed-87531247158/training/base/`: `railway-ground-truth-csv/` (dump CSV Railway,
13 September–11 November) dan `dataset_processed/` (basis ds-v0.4.0). Tanpa keduanya job hanya memakai data GCP
(sejak 15 November 2026), sehingga run terjadwal sebelum sekitar 2 Januari 2027 berakhir `insufficient_data`.
Mengunggah keduanya bukan bagian dari job. Menurut kode `spku/`, tabel `ground_truth.observation` tidak dipangkas
(tidak ada retensi atau `DELETE`/`TRUNCATE` pada tabel itu).

## Verifikasi (17 November 2026)

- `seed-graph`: `writing jakarta-20261005: 299067 nodes, 373352 edges` (id *edge* sama dengan Railway).
- `package-route` lalu `model-register` (`REGISTER_PREFIX=incoming/route/20261102T145533Z-multi-policy-bike-v1-201e7d41/`):
  `registered: morl-route-policy version 1 aliases candidate`, `RESOLVED morl-route-policy:1: all 23 files + package.json
  match.  RESULT: PASS`, `package_sha256 7774d98c...`. Diulang: `already registered ... nothing registered`.
  `PROMOTE=route:1`: `promoted: morl-route-policy:1 is production`.
- `data-worker` (eksekusi pertama): `run_status: complete`, status `degraded` karena PM2.5 dan NO₂ memakai IDW
  (`resolve_registry:RestException`: modelnya belum terdaftar di registry GCP).
- `python scripts/smoke_test.py --gateway https://gateway-87531247158.asia-southeast2.run.app --health-path /gateway-health`:
  6/6 (18 November 2026).
- `POST /v1/routes` (sepeda, Monas ke Bundaran HI) lewat gateway: HTTP 200, `route_source: policy`, `solver: morl`,
  `route_model: morl-route-policy:1`, `time_window_start: 2026-11-17T05:00:00Z`, `estimation.source: idw`.
- `GET /v1/exposure-surface` lewat gateway dan lewat `frontend` (proxy `/v1/`): HTTP 200, 1.384 sel.
- `cache-api` dan `model-registry` dipanggil langsung dari internet: 404 (ingress internal).

## Model PM2.5 dan NO₂ versi 1 (18–19 November 2026)

Dicatat 28 November 2026 dari log *job* `model-register`:

- PM2.5 (`model-register-gdj2p`): `verified: spatial-downscaling-pm25 ds-v0.3.0-723c4558fd2f ... package_sha256
  ce84b2d719560416... 13 files + package.json`, `registered: spatial-downscaling-pm25 version 1 aliases candidate`,
  `RESULT: PASS`. Promosi (`model-register-g9fw8`): `promoted: spatial-downscaling-pm25:1 is production`.
- NO₂ LightGBM (`model-register-xbqj5`): `verified: spatial-downscaling-no2 ds-v0.3.0-f658e5d2feb9 ... package_sha256
  99ab5fcedd1752c0... 5 files + package.json`, `registered: spatial-downscaling-no2 version 1 aliases candidate`,
  `RESULT: PASS`. Promosi (`model-register-l6sg4`): `promoted: spatial-downscaling-no2:1 is production`.

## Model NO₂ (28 November 2026)

XGBoost + koreksi IDW `ds-v0.4.0-9734d6e298ef` (PR #115, pemilihan model di
[`docs/experiments/model-comparison-ds-v0.4.0/`](../../docs/experiments/model-comparison-ds-v0.4.0/README.md)).
Image *job* `data-worker:fb30ad5` (`dev` setelah PR #115).

- `REGISTER_PREFIX=incoming/spatial/no2/ds-v0.4.0-9734d6e298ef/` (eksekusi `model-register-msddx`):
  `verified: ... bundle_sha256 9734d6e298ef6ec3... package_sha256 939f2ddfe7cc76e9... 5 files + package.json`,
  `registered: spatial-downscaling-no2 version 2 aliases candidate`,
  `RESOLVED spatial-downscaling-no2:2: all 5 files + package.json match.  RESULT: PASS`.
- `PROMOTE=no2:2` (eksekusi `model-register-btfsr`): `promoting spatial-downscaling-no2 version 2 (production was 1)`,
  `promoted: spatial-downscaling-no2:2 is production`.
- Siklus Data Worker pertama sesudahnya (`data-worker-xqkwl`, 13:15 UTC, *window* 12:00 UTC): NO₂ `source:
  idw_xgboost_residual`, `model_version: spatial-downscaling-no2:2`, `fallback_cells: 0`; PM2.5
  `spatial-downscaling-pm25:1`, `fallback_cells: 0`; `run_status: complete`, `status: ok`. Siklus 12:15 UTC dimulai
  sebelum promosi dan masih memakai `spatial-downscaling-no2:1` (`source: lightgbm`).

## Belum dikerjakan

- Data lama Railway (riwayat *cache* polusi, `ground_truth`, metadata MLflow) tidak dipindahkan.
- Observability terpasang (issue #112), tetapi penerima notifikasi alert belum diisi (secret `alertmanager-config`), dan
  Data Worker baru mengirim metrik ke Pushgateway setelah kode #112 di-*deploy* dari `dev`.
- *Deploy* otomatis belum pernah berjalan: ia aktif setelah PR-nya masuk ke `dev`, dan izin `sippolusi-deployer` baru
  teruji pada *run* pertama itu.
- `backend` (API lama, `src/backend/Dockerfile`) tidak di-*deploy*; Railway juga tidak menjalankannya.

## Biaya

GCP **tidak** punya batas keras seperti Railway: atur *budget alert* di Billing. Yang berjalan terus adalah Cloud SQL
`db-g1-small` (sekitar 20 ribu IDR per hari) dan VM `observability-vm` (e2-small, sekitar 13 ribu IDR per hari bersama Cloud NAT); semua layanan Cloud
Run berskala ke nol saat tidak dipakai, dan Data Worker dibayar per eksekusi. Sampai 1 Desember 2026 `observability`
dan `pushgateway` berjalan 24 jam di Cloud Run (sekitar 50 ribu IDR per hari, `docs/devops/observability-gcp.md`
bagian 8). Probe sintetis setiap
60 detik membuat `gateway` dan `frontend` tetap punya instance aktif, tetapi keduanya ditagih per request.

## Windows

`gcloud.cmd` salah mengurai argumen yang berisi spasi bila dipanggil dari Git Bash. Jalankan perintah semacam itu dari
PowerShell, atau taruh konfigurasi di berkas YAML (`scripts/gcp/jobs/`).

## PM2.5 IDW p = 1 seluruh stasiun (di-deploy 1 Desember 2026)

`deploy.sh` mengatur `SPATIAL_PM25_VERSION=idw-p1-k0`: Worker menghitung PM2.5 sebagai IDW p = 1 seluruh stasiun
langsung, tanpa bundle registry (model PM2.5 terbaik pada LOSO ds-v0.4.0). Berjalan di job `data-worker` sejak
*deploy* 1 Desember 2026 (siklus 08.15 UTC: sumber `idw_p1_all`).
Kembali ke model terdaftar: atur `SPATIAL_PM25_VERSION=production`. Confidence berbasis galat ikut berlaku pada
deploy yang sama ([kalibrasi](../../docs/experiments/confidence-calibration-ds-v0.4.0/README.md)).
