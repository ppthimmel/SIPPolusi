# Build dan runtime layanan (TI-DO-02)

Panduan membangun, menjalankan, dan memeriksa empat layanan pada tabel di bawah:
**Data Worker**, **Backend API**, **Cache API**, dan **API Gateway (NGINX custom)**.
Di Railway *development* layanan Backend saat ini tidak punya *deployment* yang
berjalan; *gateway* hanya meneruskan ke Cache API
([local-railway-parity.md](local-railway-parity.md)).
Hasil uji ada di [`verification-TI-DO-02-build-runtime.md`](verification-TI-DO-02-build-runtime.md).
Pipeline CI/CD dan aturan deployment: [`ci-cd.md`](ci-cd.md).

Konfigurasi ini tidak bergantung pada Traefik atau K3s: build memakai
Dockerfile per layanan, Railway membangun dan menjalankannya, dan NGINX custom
menjadi titik masuk publik di depan Cache API (Dokumen Desain, Tabel 3.2).
Manifes `k3s/` lama (Ingress Traefik) sudah dihapus.

## Ringkasan

| Layanan | Folder (Root Directory Railway) | Start (CMD Dockerfile) | Mode Railway | Pemeriksaan |
|---|---|---|---|---|
| Backend API | `src/backend` | `python serve.py` | Service web, restart `ON_FAILURE` | `GET /health` (hidup), `GET /health/ready` (basis data; graf rute hanya dilaporkan) |
| Cache API (API publik `/v1/routes`, `/v1/exposure-surface`, `/v1/geocode/*`; baca internal `/v1/osm`, `/v1/pollution`) | `src/backend`, *Dockerfile Path* `/src/backend/osm/Dockerfile` (dashboard) | `uvicorn osm.app:app` | Service web privat | `GET /health/live` (hidup, `HEALTHCHECK` image), `GET /health/ready` (basis data, graf aktif) |
| API Gateway | `src/gateway` | entrypoint image `nginx` | Service web publik, restart `ON_FAILURE` | `GET /healthz` |
| Data Worker | `src/data_worker` | `python main.py cycle` | Cron `15 * * * *`, restart `NEVER` | `python main.py check`, `python main.py status` (jadwal), `python main.py health` (kesegaran data) |

Setiap folder memuat `Dockerfile`, `.env.example`, dan `railway.json`
(builder, *watch path*, health check, restart, cron); `src/backend` dan
`src/data_worker` juga memuat `.dockerignore` (gateway tidak, karena isi foldernya
hanya konfigurasi NGINX dan tes). Cache API memakai folder yang sama dengan
Backend, dengan Dockerfile sendiri (`src/backend/osm/Dockerfile`, pengecualiannya
di `osm/Dockerfile.dockerignore`) dan `src/backend/osm/.env.example`, yang dipilih
lewat *Dockerfile Path* di dashboard
(panduan: [`src/backend/osm/README.md`](../../src/backend/osm/README.md)).
Railway membaca `src/backend/railway.json` untuk kedua service, jadi berkas itu
tidak boleh memuat `dockerfilePath`.
Skema log, correlation ID, metrik, dan arti setiap pemeriksaan ada di
[`observability.md`](observability.md).

> **Config as Code dihentikan Railway.** Berkas `railway.json` yang sudah
> dipakai tetap berlaku sampai **1 Desember 2026**; sejak 28 Agustus 2026
> service yang belum pernah memakainya tidak bisa mengaktifkannya. Setelah
> tanggal itu, builder, Dockerfile Path, *watch path*, health check, restart,
> dan cron harus diisi di Settings tiap service (lihat tabel di atas).
> Pengganti (Infrastructure as Code) dikerjakan terpisah.

Pemetaan jalur ke layanan hanya ada di gateway, dan gateway hanya membuka API
publik: `POST /v1/routes`, `GET /v1/exposure-surface`, `POST /v1/geocode/search`,
dan `POST /v1/geocode/reverse` ke Cache API, dengan rate limit per alamat IP. Jalur lain, termasuk `/v1/osm/*`, `/v1/pollution/*`,
dan seluruh Backend, dijawab 404 oleh gateway dan hanya dapat dicapai lewat
jaringan privat (TI-DO-05, [`src/gateway/README.md`](../../src/gateway/README.md)).
Container frontend meneruskan `/v1/*` apa adanya ke gateway (`GATEWAY_UPSTREAM`),
tidak langsung ke layanan di belakangnya, sehingga request dari aplikasi web
mendapat batas waktu, `X-Request-ID`, dan rate limit yang sama dengan klien lain.

## Konfigurasi per layanan dan environment

- **Satu image untuk semua environment.** Tidak ada Dockerfile atau berkas
  konfigurasi per environment. Yang berbeda antar-environment hanya nilai
  variabel, yang diisi pada tab Variables tiap service di Railway (atau
  `src/<layanan>/.env` untuk compose).
- **`railway.json` per layanan** memuat hal yang sama di semua environment.
  Bila suatu environment memerlukan nilai lain, pakai blok `environments` di
  berkas yang sama, bukan berkas baru. **Catatan:** pada uji 9 Oktober,
  Railway membaca blok `environments.staging` (tercatat di
  `propertyFileMapping` deployment) tetapi nilai dashboard hasil duplikasi
  environment tetap menang: cron dan perintah tidak berubah. Untuk pengaturan
  deploy (cron, start command), periksa tab Settings tiap environment
  setelah deployment.
- **`.env.example` per layanan** adalah daftar variabel dan pemiliknya. Tidak
  ada berkas env global; kredensial yang dipakai beberapa layanan (DSN
  PostgreSQL) diisi di Railway sebagai referensi `${{database.DATABASE_URL}}`
  agar tidak disalin.
- **Nama environment.** Backend membaca `ENVIRONMENT` (`development`,
  `staging`, `production`; alias `DEV`, `prod`). Bila kosong dipakai
  `RAILWAY_ENVIRONMENT_NAME` yang disuntikkan Railway; environment Railway
  selain `development` dan `production` diperlakukan sebagai `staging`.
  Di luar `development`, `DATABASE_URL` wajib.
- **Rahasia tidak masuk image.** `.dockerignore` (Cache API:
  `osm/Dockerfile.dockerignore`) mengecualikan `.env*` (kecuali `.env.example`). Railway menyuntikkan variabel saat runtime.

### Variabel

| Layanan | Variabel | Wajib | Contoh Railway |
|---|---|---|---|
| Backend | `DATABASE_URL` | di luar development | `${{database.DATABASE_URL}}` |
| Backend | `PORT` | tidak (bawaan 8000) | `8000`; gateway merujuknya |
| Backend, Data Worker | `LOG_LEVEL`, `LOG_FORMAT` | tidak | `INFO`; `json` otomatis di Railway |
| Gateway | `CACHE_API_UPSTREAM` | ya | `http://${{cache-api.RAILWAY_PRIVATE_DOMAIN}}:${{cache-api.PORT}}` (sesuaikan nama service) |
| Gateway | `PORT` | tidak | disuntikkan Railway |
| Gateway | `GATEWAY_UPSTREAM_TIMEOUT_S` | tidak (bawaan image 10) | `43`; lihat [`src/gateway/README.md`](../../src/gateway/README.md) |
| Cache API | `DATABASE_URL` | ya | `${{database.DATABASE_URL}}` |
| Cache API | `ROUTE_SOLVER_PROVIDER` | tidak (bawaan `weighted`) | `weighted` (weighted A*); `morl` untuk kebijakan MORL |
| Cache API | `MLFLOW_TRACKING_URI` | ya bila `morl` | `http://modelregistry.railway.internal:5000` |
| Cache API | `ROUTE_SOLVER_BUDGET_MS`, `ROUTE_SOLVER_FALLBACK_TIMEOUT_MS`, `ROUTE_SOLVER_GATEWAY_TIMEOUT_MS` | tidak | `40000`, `20000`, `43000`; daftar lengkap `ROUTE_SOLVER_*` di [`src/backend/solver/README.md`](../../src/backend/solver/README.md) |
| Cache API | `API_GEOCODING_URL` | tidak; kosong = pencarian lokasi nonaktif | `https://photon.komoot.io`, lihat [`docs/ti-se-12/README.md`](../ti-se-12/README.md) |
| Frontend | `GATEWAY_UPSTREAM` | tidak (bawaan `http://gateway:8080`) | `http://${{gateway.RAILWAY_PRIVATE_DOMAIN}}:${{gateway.PORT}}` |
| Data Worker | `DATABASE_URL` | ya | `${{database.DATABASE_URL}}` |
| Data Worker | `SPKU_*` | tidak | lihat [`src/data_worker/README.md`](../../src/data_worker/README.md) |

## Menjalankan secara lokal

Prasyarat: Docker. Salin `.env.example` setiap layanan menjadi `.env`
(perintahnya ada di [README](../../README.md)), termasuk `src/backend/osm/.env.example` untuk Cache API.
Kesetaraan dengan Railway *development* dan langkah *seed* (graf jalan, pendaftaran model):
[local-railway-parity.md](local-railway-parity.md). Lalu:

```bash
docker compose up --build -d
docker compose run --rm --no-deps data_worker python main.py check
python scripts/smoke_test.py --gateway http://localhost:8081 --backend http://localhost:8000
```

Catatan: di compose, `data_worker` berjalan dengan `serve --now` sehingga
langsung menjalankan satu siklus (121 permintaan ke portal SPKU). Untuk
menguji gateway dan backend saja, jalankan image satu per satu seperti di
bawah.

Tanpa compose (misalnya untuk membangun satu image):

```bash
docker build -t sippolusi-backend src/backend
docker build -f src/backend/osm/Dockerfile --target runtime -t sippolusi-cache-api src/backend
docker build -t sippolusi-gateway src/gateway
docker build -t sippolusi-data-worker src/data_worker
docker run --rm -p 8000:8000 --env-file src/backend/.env sippolusi-backend
docker run --rm -p 8001:8000 --env-file src/backend/osm/.env sippolusi-cache-api
docker run --rm -p 8081:8080 -e CACHE_API_UPSTREAM=http://host.docker.internal:8001 sippolusi-gateway
docker run --rm --env-file src/data_worker/.env sippolusi-data-worker python main.py check
```

`.env` contoh memakai host `postgres`, yang hanya dikenal di jaringan compose.

## Menyiapkan service di Railway

Untuk setiap layanan: *New Service → GitHub Repo*, lalu di Settings:

1. **Source → Root Directory**: folder pada tabel ringkasan.
2. **Build dan Deploy**: isi Dockerfile Path, *watch path*, health check,
   restart, dan cron di Settings sesuai tabel ringkasan. Service lama yang
   sudah membaca `railway.json` tetap memakainya sampai 1 Desember 2026, dan
   nilai berkas itu mengalahkan isian dashboard; service baru tidak bisa
   lagi mengaktifkan Config as Code.
3. **Variables**: sesuai tabel variabel di atas.
   Deploy manual: *Deploy latest commit* di dashboard, atau
   `railway up --service <nama> --environment <env> --ci` dari **akar
   repositori**. Jangan pakai `railway up src/<folder> --path-as-root`:
   Root Directory service tetap diterapkan pada unggahan sehingga build gagal
   (`Root directory "src/backend" was not found`). `.railwayignore`
   mengecualikan data dan dokumen agar unggahan tidak ditolak (413).
4. **Networking**: hanya **gateway** (dan frontend) yang diberi domain
   publik. Layanan lain dijangkau lewat `*.railway.internal`; langkah
   menutup domain publik dan TCP proxy basis data serta uji jaringannya ada
   di [`private-networking.md`](private-networking.md) (TI-DO-04).

Environment `staging` (proyek `humble-endurance`) dibuat dengan menduplikasi
`development`, lalu hanya menyisakan `database`, `backend`, dan service baru
`gateway`. Basis datanya terpisah dan kosong saat dibuat. Data Worker tidak
dipasang permanen di staging agar portal SPKU tidak disapu dua kali per jam;
untuk mengujinya, tambahkan service-nya, kosongkan **Cron Schedule** dan isi
**Custom Start Command** `python main.py check` di Settings → Deploy sebelum
deploy, lalu baca log-nya.

Untuk Data Worker, migrasi data historis dari SQLite ada di
[`src/data_worker/README.md`](../../src/data_worker/README.md#migrasi-dari-sqlite).

## Kegagalan build dan start

Setiap kegagalan menghentikan proses dengan pesan yang menyebut penyebab dan
cara memperbaikinya, tanpa mengulang kata sandi.

| Tahap | Pemeriksaan | Contoh pesan |
|---|---|---|
| Build backend | `python -c "import main"` | `build check failed: 'import main' raised; see the traceback above (missing package in requirements.txt?)` |
| Build Data Worker | impor modul yang dipakai siklus (`preflight.RUNTIME_MODULES`) | `build check gagal: modul 'spatial_model.inference' gagal diimpor (ModuleNotFoundError: ...); periksa requirements.txt lalu build ulang image.` |
| Build gateway | tahap `test` (`tests/run.sh`): validasi variabel, render template lewat entrypoint asli + `nginx -t`, routing ke upstream tiruan, rate limit 429, 502/504 | baris `FAIL  ...` per kasus, atau `nginx: [emerg] ...` dengan nomor baris |
| Start backend | `settings.load_settings()` sebelum port dibuka; kode keluar 2 | `- DATABASE_URL is required in staging; set it in the service variables (Railway: ${{database.DATABASE_URL}}).` |
| Start gateway | `10-validate-env.sh` sebelum template dirender; kode keluar 1. Nilai upstream yang ditolak tidak dicetak | `gateway: invalid configuration: CACHE_API_UPSTREAM is not set; Railway: http://cache-api.railway.internal:8000 (the service built from src/backend/osm/Dockerfile), compose: http://cache_api:8000` |
| Start Data Worker | `preflight.config_problems()` sebelum siklus; kode keluar 2 | `- DATABASE_URL belum diatur. Lokal: salin src/data_worker/.env.example ke .env; Railway: isi dengan referensi ${{database.DATABASE_URL}} ...` |

Backend dan Data Worker melaporkan seluruh masalah konfigurasi sekaligus;
gateway berhenti pada masalah pertama.
Basis data yang tidak terjangkau **tidak** menghentikan backend: proses tetap
hidup, `/health` tetap 200, dan `/health/ready` menjawab 503 sampai basis data
kembali, agar gangguan basis data tidak berubah menjadi gangguan seluruh API.

Kode keluar Data Worker: `0` berhasil, `1` ada langkah siklus atau
pemeriksaan yang gagal, `2` konfigurasi tidak sah (portal tidak disentuh).

## Health check

| Endpoint | Arti | Dipakai oleh |
|---|---|---|
| Gateway `GET /healthz` → 200 | Proses NGINX hidup | Health check deploy Railway (`railway.json`) |
| Backend `GET /health` → 200 | Proses hidup dan melayani | Health check deploy Railway, compose |
| Backend `GET /health/ready` → 200/503 | Basis data menjawab `SELECT 1` dalam 3 detik | Smoke test, pemantauan |
| Data Worker `python main.py check` | Konfigurasi, impor modul, koneksi + PostGIS | Sebelum mengaktifkan cron, diagnosis |

Respons readiness hanya memuat `ok`, `not_configured`, atau `unavailable`;
rincian galat ada di log. Pemisahan hidup/siap yang lebih lengkap dan sinyal
job tertinggal adalah cakupan TI-DO-08.

## Logging

- Semua layanan menulis ke **stdout**. Railway menandai stderr sebagai
  `error`; sebelumnya setiap baris INFO Data Worker tampil sebagai galat.
- Di Railway, Backend dan Data Worker menulis satu objek JSON per baris
  (`time`, `level`, `logger`, `message`), sehingga filter level di Log
  Explorer berfungsi (`@level:error`). Di lokal formatnya teks biasa; ubah
  dengan `LOG_FORMAT=json|text`.
- Kredensial disamarkan pada teks akhir, termasuk *traceback*:
  `postgresql://user:***@host`, `password=***`, `token=***`, serta nilai
  variabel yang namanya memuat `PASSWORD`, `SECRET`, `TOKEN`, `_KEY`,
  `DATABASE_URL`, atau `DSN`.
- Gateway menulis log akses JSON tanpa query string, header, isi request,
  alamat klien, atau user agent, dan menyertakan `request_id` yang sama dengan
  header `X-Request-ID` pada respons.

Membaca log: `railway logs --service <nama> --environment <env>` atau tab
Deployments → View logs. Untuk satu request, cari `request_id` dari header
`X-Request-ID`.

## Smoke test

`scripts/smoke_test.py` (pustaka standar saja) memeriksa gateway hidup,
`POST /v1/routes` dan `GET /v1/exposure-surface` lewat gateway sampai Cache API,
jalur internal (`/v1/osm/version`, `/v1/routes/solve`, `/health`) dijawab 404
oleh gateway, serta (bila `--backend` diberikan) liveness dan readiness backend.
Kode keluar 1 bila ada pemeriksaan gagal.

Pemeriksaan lewat gateway menguji bahwa layanan yang benar menjawab, bukan
bahwa datanya tersedia. Environment baru tanpa graf jalan tetap lulus selama
Cache API menjawab dengan galat seragamnya sendiri (misalnya 503
`cache_unavailable`). 502/504 dari gateway, 404 dari gateway untuk jalur
publik, atau 429 dinyatakan gagal. Smoke test mengirim empat request ke API
publik, jauh di bawah batas rate limit.

```bash
python scripts/smoke_test.py --gateway https://<domain-gateway>
```

Backend tidak punya domain publik di Railway, jadi `--backend` hanya dipakai
bila backend dapat dijangkau langsung (lokal: `--backend http://localhost:8000`).

Data Worker tidak memiliki endpoint HTTP; smoke test-nya adalah
`python main.py check` di dalam image yang sama (lokal) dan status keluar
eksekusi cron terakhir di Railway (`railway logs --service data_worker`).

## Lihat juga

- [`docs/software/technical-runbook.md`](../software/technical-runbook.md): runbook operasional dan stack E2E
- [`src/model_registry/README.md`](../../src/model_registry/README.md): registry model (MLflow)
- [`src/backend/solver/README.md`](../../src/backend/solver/README.md): penyedia rute dan variabel `ROUTE_SOLVER_*`
