# Templat rahasia dan konfigurasi teredaksi (TI-DO-10)

Semua yang dibutuhkan untuk membangun ulang lingkungan GCP **tanpa** menyalin rahasia. Nilai rahasia tidak pernah ada
di repositori: hanya namanya, pemakainya, bentuknya, dan cara membuatnya. Konfigurasi non-rahasia (variabel lingkungan,
ukuran, skala, jaringan) sudah lengkap di [`config-snapshot.json`](config-snapshot.json) dan
[`scripts/gcp/deploy.sh`](../../../scripts/gcp/deploy.sh); variabel dari Secret Manager tercatat di sana sebagai
`secret:<nama>:latest`.

## Secret Manager

Buat dengan nilai dari stdin, tanpa menampilkannya dan tanpa berkas sementara:

```bash
read -rs V && printf '%s' "$V" | gcloud secrets create <nama> --project=sippolusi --replication-policy=automatic --data-file=- && unset V
```

Mengganti nilai: `gcloud secrets versions add <nama> --data-file=-` (layanan dan job membaca `latest`).

| Secret | Dipakai oleh | Bentuk nilai (tanpa nilai asli) | Asal nilai |
|---|---|---|---|
| `database-url` | `cache-api` (`DATABASE_URL`), job `data-worker`, `seed-graph` | `postgresql://<pengguna>:<kata sandi>@<IP privat Cloud SQL>:5432/<basis data>`, bentuk yang sama dengan `.env.example` | pengguna Cloud SQL yang dibuat saat penyiapan; kata sandi acak |
| `mlflow-backend-store-uri` | `model-registry` (`MLFLOW_BACKEND_STORE_URI`) | DSN PostgreSQL yang sama dengan `?options=-csearch_path=mlflow` (lihat `.env.example`) | sama dengan di atas |
| `earthdata-token` | job `data-worker` (`EARTHDATA_TOKEN`, VIIRS VNP46A2) | token Earthdata Login, berlaku 60 hari | akun Earthdata pemilik proyek |
| `gateway-proxy-token` | `gateway` dan `frontend` (`GATEWAY_PROXY_TOKEN`) | 48 huruf dan angka acak | dibuat otomatis oleh `deploy.sh app-setup` (sejak PR #131, lihat CHANGELOG) |
| `grafana-admin-password` | `observability` (Grafana, `GF_SECURITY_ADMIN_PASSWORD`) | 32 karakter acak | dibuat otomatis oleh `deploy.sh observability-setup` |
| `alertmanager-config` | VM `observability-vm` (dibaca `startup.sh` saat *boot*) | konfigurasi Alertmanager lengkap, salinan `src/observability/alertmanager/alertmanager.example.yml` dengan alamat pengirim dan penerima diisi | tim |
| `alertmanager-smtp-password` | VM `observability-vm` (berkas `/etc/alertmanager/smtp/password`) | *app password* Gmail 16 huruf | akun Gmail pengirim (`scripts/gcp/README.md`, "Notifikasi email") |

Akses ke secret diberikan per secret oleh `deploy.sh observability-setup` (observability) dan saat penyiapan GCP
(`database-url`, `mlflow-backend-store-uri`, `earthdata-token`). Rinciannya di
[`scripts/gcp/README.md`](../../../scripts/gcp/README.md#rahasia-dan-akun-layanan).

## Yang bukan rahasia tetapi harus sama

| Item | Nilai | Tempat |
|---|---|---|
| Proyek, nomor, region | `sippolusi`, `87531247158`, `asia-southeast2` | `deploy.sh`, `deploy-gcp.yml` |
| URL antarlayanan | `https://<layanan>-87531247158.asia-southeast2.run.app` (deterministik) | `deploy.sh` (`url()`) |
| Model yang dipakai Data Worker | `SPATIAL_PM25_VERSION=idw-p1-k0`, `SPATIAL_NO2_VERSION=production` | `deploy.sh data_worker` |
| Penyedia rute | `ROUTE_SOLVER_PROVIDER=weighted` (sejak PR #132; sebelumnya `morl`) | `deploy.sh cache_api` |
| Tag image observability | `OBS_IMAGE_TAG=45e7592bf2ed` | dibangun manual (`scripts/gcp/README.md`) |
| Workload Identity | `assertion.repository_id=='1386978923' && assertion.ref=='refs/heads/dev' && assertion.job_workflow_ref=='ppthimmel/SIPPolusi/.github/workflows/deploy-gcp.yml@refs/heads/dev'` | `scripts/gcp/wif-provider.yaml` |

Kunci akun layanan tidak dipakai di mana pun: GitHub Actions masuk lewat Workload Identity Federation, layanan dan job
memakai akun layanan terlampir.
