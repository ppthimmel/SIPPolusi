# Bukti verifikasi TI-DO-10 — pembekuan konfigurasi dan pemulihan

Issue #33. Basis: cabang `TI-DO-10` dari `dev` @ `349f163`, 1 Desember 2026. Proyek GCP `sippolusi`. Semua
pembacaan GCP memakai perintah `gcloud describe`/`list` (hanya baca); tidak ada nilai secret yang dibaca.

## Kriteria penerimaan

| Kriteria | Bukti | Hasil |
|---|---|---|
| Versi setiap layanan dan model final tercatat serta dapat dipetakan ke commit/artefaknya | [`freeze/release-manifest.md`](freeze/release-manifest.md), `config-snapshot.json` | lulus |
| Konfigurasi cukup untuk membangun ulang tanpa menyalin rahasia | `config-snapshot.json`, `scripts/gcp/deploy.sh`, [`freeze/secrets.template.md`](freeze/secrets.template.md) | lulus |
| Runbook pemulihan menyebutkan urutan layanan dan pemeriksaan pascapemulihan | [`recovery-runbook.md`](recovery-runbook.md), bagian 2 (12 langkah) dan 4 (9 pemeriksaan) | lulus |
| Tidak ada perubahan konfigurasi tidak terlacak setelah pembekuan tanpa changelog | `config_snapshot.py --check`, job CI `test / config changelog`, aturan di `CHANGELOG.md` | lulus |

## 1. Versi dan pemetaan

**Image.** Setiap layanan dan job Cloud Run membawa tag commit, dan digest tujuannya dibaca dari Artifact Registry
(`gcloud artifacts docker images describe`). Hasilnya:
- **Aplikasi:** `61d63e97c471…` (merge #128). `git diff --stat 61d63e9 349f163 -- . ':!docs' ':!scripts/gcp' ':!*.md'`
  kosong, jadi kode aplikasinya sama dengan kepala `dev`.
- **Observability:** `45e7592bf2ed` (`git cat-file -t` → `commit`, 26 November).

**Model.** `package_sha256` dihitung ulang dari `package.json` setiap paket di
`gs://sippolusi-mlflow-87531247158/artifacts/incoming/`:
- **Rute:** `7774d98c…b38d0`, sama dengan log Cache API 1 Desember: `route_model_load outcome=ok
  model=morl-route-policy:1 package_sha256=7774d98c5939af17…`.
- **NO₂ v2:** `939f2ddf…c1a71d`, sama dengan awalan di `gcp-deployment-status.md`.
- **PM2.5 v1:** `ce84b2d7…a493ab`, sama dengan bukti TI-DO-10b.

**Produksi.** Siklus Data Worker 1 Desember 08.15 UTC berakhir `ok`, dengan:
- `model_version spatial-downscaling-no2:2`, sumber `idw_xgboost_residual`;
- PM2.5 `idw-p1-k0`, sumber `idw_p1_all`;
- graf `jakarta-20261005`.

## 2. Snapshot teredaksi

`python3 scripts/gcp/config_snapshot.py --write docs/devops/freeze/config-snapshot.json`, 1 Desember 08.51 UTC
(±60 detik). Ditulis ulang dua kali, keduanya tercatat di "Setelah pembekuan" `CHANGELOG.md`:
- 09.16 UTC: hanya `secret_mounts` menjadi `volume_mounts`;
- 10.35 UTC: tier Cloud SQL `db-g1-small`. Sebelum penulisan ulang, `--check` melaporkan tepat satu perbedaan,
  `~ cloud_sql.sippolusi-db.tier: "db-f1-micro" -> "db-g1-small"`. Ini contoh nyata pemeriksaan penyimpangan pada
  perubahan sungguhan.

| Bagian | Isi |
|---|---|
| Cloud Run | 6 layanan, 4 job |
| Cloud Scheduler | 1 jadwal |
| Cloud SQL | 1 instance |
| Compute Engine | 1 VM |
| Jaringan | 2 subnet, 6 aturan *firewall*, 1 router dengan Cloud NAT, alamat tetap, 1 zona DNS privat |
| Secret Manager | 6 secret (nama dan status versi saja) |
| Akun layanan | 6 |
| Lainnya | 3 *bucket*, 1 repositori Artifact Registry, 2 metrik log, 1 *provider* Workload Identity |

Pemeriksaan isi berkas (23.327 bita):
- pola kredensial (`://user:pass@`, `ya29.`, `AKIA…`, kunci privat): **0**;
- alamat email akun pengguna: **0**;
- semua variabel Cloud Run yang berasal dari secret tercatat sebagai `secret:<nama>:latest`: `DATABASE_URL`,
  `EARTHDATA_TOKEN`, `MLFLOW_BACKEND_STORE_URI`, `GF_SECURITY_ADMIN_PASSWORD`;
- *startup script* VM: sha256 `0b8f060a…` = `scripts/gcp/observability-vm/startup.sh`.

## 3. Pemeriksaan penyimpangan

| Uji | Hasil |
|---|---|
| `--check` terhadap snapshot yang baru ditulis | `no drift`, kode keluar 0 |
| `--check` terhadap salinan yang diubah: `minScale` pushgateway, `THREADS` Data Worker, `disabled` aturan deny | 3 perbedaan dengan jalur tepat, misalnya `~ cloud_run_jobs.data-worker.containers[0].env.THREADS: "4" -> "2"`; kode keluar 1 |
| `--check` lagi setelah perubahan format *diff* | `no drift`, kode keluar 0 |
| `--check` tanpa `gcloud` di `PATH` | `snapshot failed: … 'gcloud'`, kode keluar 2 (bukan 1) |
| `--check` dengan jalur snapshot salah, berkas JSON rusak, atau JSON yang bukan objek | `snapshot failed: FileNotFoundError` / `JSONDecodeError` / `AttributeError`, kode keluar 2, sebelum panggilan `gcloud` |
| Snapshot ditulis ulang setelah review (`secret_mounts` → `volume_mounts`) | hanya nama kolom berubah; `--check` `no drift`; tanpa CRLF |

## 4. Penjaga changelog di CI

`scripts/ci/check_config_changelog.py`, job `test / config changelog` (dalam `needs` `ci-passed`):

- `python3 -m unittest discover -s scripts/ci -p 'test_*.py'`: **5 lulus**. Yang diuji:
  - jalur konfigurasi, termasuk `ci.yml` dan `src/frontend/default.conf.template`;
  - dokumentasi, uji, dan kode aplikasi yang bukan konfigurasi;
  - perubahan konfigurasi tanpa changelog ditolak;
  - berkas konfigurasi yang dipindahkan tetap dihitung;
  - perubahan non-konfigurasi lolos.
- Repositori git sementara: `scripts/gcp/deploy.sh` dipindahkan ke `deploy.sh` dan diubah. Pemeriksa menolak
  `scripts/gcp/deploy.sh` (`--no-renames`), kode keluar 1.
- Dijalankan pada rentang PR #129 (`61d63e9...349f163`, sebelum ada changelog): menolak `scripts/gcp/deploy.sh` dan
  `scripts/gcp/observability-vm/startup.sh`, kode keluar 1.
- PR ini mengubah `scripts/gcp/` bersama `CHANGELOG.md`, jadi lolos.

## 5. Build frontend yang dapat direproduksi

`src/frontend/Dockerfile` kini menyalin `package-lock.json` dan memakai `npm ci`:
- `npm ci` atas `package.json` dan `package-lock.json` di folder terpisah: 84 paket terpasang, jadi *lockfile* sesuai
  dengan `package.json`;
- `docker build src/frontend` (tahap `build` dan image akhir) berhasil; di dalam image `rollup` 4.64.0 (versi yang
  dikunci, bukan 4.69.2 yang membuat *deploy* `349f163` gagal), dan `dist/` terbentuk.
- Dengan versi `package-lock.json` (`rollup` 4.64.0, `postcss` 8.5.29, `@mapbox/tiny-sdf` 2.2.0), di salinan bersih
  `src/frontend`: `vitest` 19 berkas, 212 uji lulus; `tsc --noEmit` bersih; `npm run build` berhasil.
- `pnpm-lock.yaml` yang dihapus berbeda pada 30 dari 130 paket (versi sedikit lebih baru), jadi versi yang dikirim
  image adalah versi `package-lock.json` yang diuji di atas.

## 6. Keterbatasan

- Runbook pemulihan penuh tidak dijalankan ulang dari nol: itu akan menghapus dan membuat ulang sumber daya produksi.
  Setiap langkahnya sudah pernah dijalankan dengan perintah yang sama:
  - deploy GCP 17–18 November;
  - seed graf dan registrasi model 18–28 November;
  - observability 26 November dan 1 Desember.
- Pemeriksaan pascapemulihan bagian 4 runbook sama dengan pemeriksaan *rollout* observability 1 Desember (keenam
  target `up`, 28 aturan, Alertmanager dengan email) dan verifikasi GCP 17 November (uji asap 6/6).
- Registry MLflow hanya dapat diakses dari VPC. Versi dan alias diambil dari log layanan dan dokumentasi
  registrasi, bukan dari kueri langsung ke registry.
