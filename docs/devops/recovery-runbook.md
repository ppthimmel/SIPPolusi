# Runbook pemulihan dan *rollback* GCP (TI-DO-10)

Cara mengembalikan SIPPolusi di proyek GCP `sippolusi` ke keadaan yang dibekukan pada 1 Desember 2026
([manifest](freeze/release-manifest.md), [snapshot](freeze/config-snapshot.json)), sebagian atau seluruhnya, dan cara
memeriksa hasilnya. Perintah GCP lengkap ada di [`scripts/gcp/README.md`](../../scripts/gcp/README.md); runbook ini
menetapkan urutan dan pemeriksaannya. Untuk stack lokal, lihat
[`docs/software/technical-runbook.md`](../software/technical-runbook.md).

**Prasyarat:** `gcloud` masuk dengan akun admin proyek; *working tree* bersih pada commit yang dipulihkan (keadaan
beku: `349f163`); `export PROJECT_NUMBER=87531247158`. Jangan pernah menampilkan atau menulis nilai secret: buat dan
baca hanya lewat stdin ([templat](freeze/secrets.template.md)).

## 1. Apa yang dapat dipulihkan

| Komponen | Disimpan di | Sumber pemulihan | Bila hilang |
|---|---|---|---|
| Image layanan dan job | Artifact Registry `sippolusi`, tag SHA commit | build ulang dari commit (CI, atau `gcloud builds submit` dengan `scripts/gcp/cloudbuild.yaml`) | tidak ada data hilang |
| Konfigurasi layanan, job, VM, jaringan | `scripts/gcp/deploy.sh` | `deploy.sh`, dibandingkan dengan `config-snapshot.json` | tidak ada data hilang |
| Graf jalan `jakarta-20261005` | Cloud SQL skema `osm` | job `seed-graph` dari `gs://sippolusi-seed-87531247158` | tidak ada (seed ulang) |
| Artefak model | `gs://sippolusi-mlflow-87531247158/artifacts/` (tanpa *versioning*) | paket asli di `artifacts/incoming/…` | bila *bucket* hilang: unggah ulang paket dari PIC/eksperimen |
| Registry model (versi, alias) | Cloud SQL, basis data MLflow | daftar ulang dengan job `model-register` dari `artifacts/incoming/…`, lalu promosi | nomor versi baru; alias harus diberikan ulang |
| Cache polusi | Cloud SQL skema `pollution` | Data Worker menulis ulang setiap jam | riwayat jendela lama |
| Data SPKU | Cloud SQL skema `ground_truth` | pengambilan berlanjut setiap jam | **riwayat sebelum kejadian** |
| Riwayat siklus | Cloud SQL `worker.cycle_run` | — | riwayat |
| Metrik | disk VM `observability-vm` (15 hari) | — | riwayat metrik saja |
| Log | Cloud Logging, 30 hari | — | setelah 30 hari |

> **Risiko terbuka.** Cloud SQL `sippolusi-db` berjalan **tanpa backup otomatis, tanpa point-in-time recovery, dan
> tanpa deletion protection** (snapshot: `backups_enabled false`, `deletion_protection false`). Kehilangan instance
> berarti kehilangan riwayat SPKU, riwayat siklus, dan registry MLflow. Rekomendasi (keputusan pemilik, ada
> biayanya kecil): `gcloud sql instances patch sippolusi-db --backup-start-time=18:00 --deletion-protection`, lalu
> catat di [CHANGELOG](../../CHANGELOG.md) dan perbarui snapshot.

## 2. Pemulihan penuh: urutan layanan

Ikuti urutan ini; setiap langkah bergantung pada langkah sebelumnya. Lewati langkah yang sumber dayanya masih ada.

1. **Jaringan.** VPC `default` (mode otomatis, Private Google Access pada subnet `default`), rentang
   `sippolusi-psa-range` 10.92.64.0/20 dan *peering* layanan untuk Cloud SQL, zona DNS privat `run-app-private`
   (`*.run.app` → 199.36.153.8/30). Keadaannya ada di `config-snapshot.json` bagian `network`;
   [`scripts/gcp/README.md`, "Jaringan"](../../scripts/gcp/README.md#jaringan).
2. **Akun layanan dan IAM.** `sippolusi-app`, `sippolusi-registry`, `sippolusi-tools`, `sippolusi-deployer`,
   `sippolusi-observability` dengan peran di `config-snapshot.json` (`service_accounts`) dan
   [`scripts/gcp/README.md`](../../scripts/gcp/README.md#rahasia-dan-akun-layanan). Workload Identity
   `github/sippolusi-dev`: `scripts/gcp/wif-provider.yaml`.
3. **Cloud SQL.** PostgreSQL 18, `db-custom-1-3840` (sejak 2 Desember 2026; sebelumnya `db-g1-small`; lihat CHANGELOG), Query Insights menyala, 10 GB SSD, IP privat saja di
   VPC `default`; buat basis data dan
   pengguna aplikasi serta PostGIS. Data Worker membuat skema `osm`, `pollution`, `ground_truth`, `worker` pada siklus
   pertama.
4. **Secret.** Semua secret di [templat](freeze/secrets.template.md), lewat stdin.
5. **Bucket.** `sippolusi-mlflow-<nomor>` (artefak MLflow) dan `sippolusi-seed-<nomor>` (graf jalan, set rute),
   privat, akses seragam. Unggah ulang isi seed bila hilang.
6. **Image.** Push commit ke `dev` (CI membangun dan mendorong semua image), atau `gcloud builds submit` per image.
   Image observability: `scripts/gcp/README.md`, "Observability" (`OBS_IMAGE_TAG`).
7. **Model Registry:** `scripts/gcp/deploy.sh registry`.
8. **Graf jalan:** `gcloud run jobs replace scripts/gcp/jobs/seed-graph.yaml --region asia-southeast2`, lalu
   `gcloud run jobs execute seed-graph --region asia-southeast2 --wait`. Harus mencetak
   `writing jakarta-20261005: 299067 nodes, 373352 edges`.
9. **Model.** `scripts/gcp/deploy.sh model-register`, lalu untuk setiap paket di manifest:
   `gcloud run jobs execute model-register --region asia-southeast2 --update-env-vars REGISTER_PREFIX=incoming/<…>/ --wait`
   dan `--update-env-vars PROMOTE=<route|no2|pm25>:<versi>`. Periksa `package_sha256` yang dilaporkan dengan manifest.
10. **Cache API, gateway, frontend, Data Worker:** `scripts/gcp/deploy.sh all` (urutan di dalamnya: registry,
    cache-api, gateway, frontend, data-worker, model-register). Cloud Scheduler `data-worker-hourly`: `15 * * * *`
    UTC, POST ke `…/jobs/data-worker:run` dengan akun `sippolusi-tools` (`config-snapshot.json`, `cloud_scheduler`).
11. **Observability:** `scripts/gcp/deploy.sh observability-setup`, lalu
    `OBS_IMAGE_TAG=45e7592bf2ed scripts/gcp/deploy.sh observability` (pushgateway, VM, Grafana).
12. **Pemeriksaan** (bagian 4), lalu `python3 scripts/gcp/config_snapshot.py --check docs/devops/freeze/config-snapshot.json`.
    Perbedaan yang diharapkan hanya nama revisi dan digest image yang dibangun ulang.

## 3. *Rollback* sebagian

Setiap *rollback* yang tidak lewat `dev` akan ditimpa *deploy* CI berikutnya. Setelah keadaan aman, lakukan perubahan
yang sama di `dev` lewat PR dengan entri [CHANGELOG](../../CHANGELOG.md).

| Situasi | Langkah cepat | Langkah permanen |
|---|---|---|
| Revisi Cloud Run baru bermasalah | `gcloud run revisions list --service <svc> --region asia-southeast2`, lalu `gcloud run services update-traffic <svc> --region asia-southeast2 --to-revisions=<revisi lama>=100` | `git revert` merge yang bersangkutan di `dev` |
| Image job Data Worker bermasalah | `gcloud run jobs update data-worker --region asia-southeast2 --image=asia-southeast2-docker.pkg.dev/sippolusi/sippolusi/data-worker:<sha lama>` | `git revert` di `dev` |
| Model NO₂ v2 bermasalah | `gcloud run jobs update data-worker --region asia-southeast2 --update-env-vars SPATIAL_NO2_VERSION=1` (angka = versi tertentu; job `model-register` tidak memindahkan `production` mundur) | ubah `deploy.sh data_worker` lewat PR |
| PM2.5 kembali ke ST-GNN terdaftar | `--update-env-vars SPATIAL_PM25_VERSION=production` pada job yang sama | ubah `deploy.sh data_worker` lewat PR |
| Model rute bermasalah | `gcloud run services update cache-api --region asia-southeast2 --update-env-vars ROUTE_SOLVER_MODEL_SELECTOR=<versi>`, atau `ROUTE_SOLVER_PROVIDER=weighted` (A* berbobot) | ubah `deploy.sh cache_api` lewat PR |
| Observability | `OBS_IMAGE_TAG=<tag lama> scripts/gcp/deploy.sh observability` | — |
| Ragu apa yang berubah | `python3 scripts/gcp/config_snapshot.py --check docs/devops/freeze/config-snapshot.json` | — |

`--update-env-vars` hanya mengubah variabel yang disebut; jangan memakai `--set-env-vars` (menghapus variabel lain).

## 4. Pemeriksaan pascapemulihan

Jalankan semuanya; hasil yang diharapkan adalah keadaan saat pembekuan.

| Pemeriksaan | Perintah | Hasil yang diharapkan |
|---|---|---|
| Uji asap lewat gateway | `python3 scripts/smoke_test.py --gateway https://gateway-87531247158.asia-southeast2.run.app --health-path /gateway-health` | 6/6 lulus |
| Rute | `POST /v1/routes` lewat gateway (contoh di [`scripts/gcp/README.md`, "Verifikasi"](../../scripts/gcp/README.md#verifikasi-17-november-2026)) | HTTP 200, `route_source policy`, `solver morl`, `route_model morl-route-policy:1` |
| Model rute | log `cache-api`: `route_model_load outcome=ok` | `package_sha256 7774d98c5939…` (manifest) |
| Heatmap | `GET /v1/exposure-surface` lewat gateway dan frontend | HTTP 200, sel > 0 |
| Layanan internal tertutup | `curl` ke URL `cache-api`, `model-registry`, `pushgateway` dari internet | 404 |
| Siklus Data Worker | `gcloud run jobs execute data-worker --region asia-southeast2 --wait`, atau tunggu menit ke-15 | log `job_finished … status=ok` (atau `degraded` bila sumber eksternal mati); `model_version spatial-downscaling-no2:2`, sumber PM2.5 `idw_p1_all` |
| Observability | Grafana → API datasource: `/api/datasources/proxy/uid/prometheus/api/v1/targets` | keenam target `up`; 5 grup, 28 aturan; Alertmanager dengan *receiver* email |
| Metrik Data Worker | Prometheus `sippolusi_job_last_finished_timestamp_seconds` | umur < 1 jam setelah siklus |
| Konfigurasi | `python3 scripts/gcp/config_snapshot.py --check docs/devops/freeze/config-snapshot.json` | hanya perbedaan yang direncanakan |

Simpan ID permintaan, ID siklus, revisi, dan log teredaksi sebagai bukti. Jangan menyalin DSN, token, atau koordinat
perjalanan ke laporan.

## 5. Jebakan yang sudah diketahui

- `/healthz` tidak dapat dipanggil di Cloud Run (jalur berakhiran `z` dicadangkan); pakai `/gateway-health`.
- VM Container-Optimized OS menolak koneksi masuk selain SSH di iptables; `startup.sh` membuka 9090 dan 9093.
- *Network tag* Cloud Run tidak berlaku pada aturan *firewall ingress*; Grafana dibatasi lewat subnetnya sendiri
  (`observability-grafana`, 10.93.0.0/26).
- Cloud SQL mudah jenuh. Dengan `db-f1-micro`, heatmap yang di-*zoom out* dan rute melewati `statement_timeout`; sejak
  1 Desember tier-nya `db-g1-small`. Banyak heatmap *zoom out* serentak tetap dapat ditolak (`surface_busy`) atau
  melewati 6 detik; batas heatmap ada di PR #122.
  > **Usang untuk rute (2 Desember 2026).** Uji beban #111 menunjukkan rute jauh berurutan menghabiskan pool
  > koneksi bahkan pada 1 req/s. Kini graf dan bobot rute dilayani dari memori Cache API, dan tier Cloud SQL
  > `db-custom-1-3840`: lihat [`route-memory-cache.md`](route-memory-cache.md). Batas heatmap di atas tetap berlaku.
  > Setelah `cache-api` dipulihkan, rute membaca basis data sampai log `city graph ... loaded into memory` dan
  > `window weights ... loaded into memory` muncul.
- Server GEOS-CF NCCS kadang *timeout* atau menjawab sebagian; sumber itu `unavailable`/`failed` tanpa menghentikan
  estimasi.
- `gcloud` di Git Bash Windows salah mengurai argumen berspasi; pakai PowerShell atau berkas YAML job.
