# Pembekuan konfigurasi (TI-DO-10)

Konfigurasi final SIPPolusi di GCP dibekukan pada **1 Desember 2026, 08.51 UTC**, untuk penyerahan proyek dan
reproduksibilitas penelitian (issue #33). Snapshot selalu menggambarkan keadaan terkini (`generated_at`); setiap
perubahan sesudah 08.51 UTC tercatat di bagian "Setelah pembekuan" `CHANGELOG.md`.

| Berkas | Isi |
|---|---|
| [`release-manifest.md`](release-manifest.md) | versi setiap layanan, job, dan model, dipetakan ke commit, digest image, dan `package_sha256` |
| [`config-snapshot.json`](config-snapshot.json) | keadaan GCP yang terbaca, teredaksi: Cloud Run, Scheduler, Cloud SQL, VM, jaringan, secret (nama dan status versi saja), akun layanan, *bucket*, Artifact Registry, metrik log, Workload Identity |
| [`secrets.template.md`](secrets.template.md) | secret yang dibutuhkan (nama, pemakai, bentuk, cara membuat) tanpa nilai |
| [`../recovery-runbook.md`](../recovery-runbook.md) | urutan pemulihan, *rollback*, dan pemeriksaan pascapemulihan |
| [`../../../CHANGELOG.md`](../../../CHANGELOG.md) | catatan perubahan final, isu operasional terbuka, dan perubahan setelah pembekuan |

Alamat `https://sippolusi.cloud.run/` digunakan sebagai alamat custom frontend pada sesi
usability testing menurut peneliti. Snapshot mencatat konfigurasi layanan Cloud Run,
tetapi tidak memverifikasi mekanisme pemetaan alamat custom tersebut ke layanan.

## Snapshot dan pemeriksaan penyimpangan

```bash
python3 scripts/gcp/config_snapshot.py --check docs/devops/freeze/config-snapshot.json   # 0 sama, 1 ada perubahan, 2 gagal
python3 scripts/gcp/config_snapshot.py --write docs/devops/freeze/config-snapshot.json   # setelah perubahan yang dicatat
```

`config_snapshot.py` hanya menjalankan perintah `gcloud describe`/`list`, jadi cukup akun dengan akses baca. Kode
keluar 2 berarti skrip sendiri gagal (login `gcloud` kedaluwarsa, izin kurang, `gcloud` tidak ada, atau nilai mirip
rahasia), bukan penyimpangan. Skrip berjalan juga di Windows (`gcloud.cmd`) dan selalu menulis UTF-8 dengan `\n`. Ia
tidak pernah membaca nilai secret:
- variabel dari Secret Manager dicatat sebagai `secret:<nama>:latest`;
- variabel biasa dengan nama mirip rahasia, atau kunci metadata VM seperti itu, menghentikan skrip;
- seluruh isi dipindai pola kredensial sebelum ditulis atau dibandingkan;
- di IAM hanya akun layanan yang dicatat, bukan akun pengguna.

Yang sengaja tidak dicatat karena berubah sendiri: blok IP `SERVERLESS` Cloud Run dan IP otomatis Cloud NAT. *Startup
script* VM dicatat sebagai sha256 dan dibandingkan dengan `scripts/gcp/observability-vm/startup.sh`.

## Aturan setelah pembekuan

1. **Lewat PR.** Perubahan konfigurasi *deploy* masuk lewat PR ke `dev` dengan entri di bagian "Setelah pembekuan"
   `CHANGELOG.md`. Job CI `test / config changelog` (bagian dari `ci-passed`) menolak PR yang mengubah `scripts/gcp/`,
   `deploy-gcp.yml`, `ci.yml` (yang menentukan kapan dan dari cabang mana *deploy* berjalan), konfigurasi gateway,
   NGINX frontend (`src/frontend/default.conf.template`), konfigurasi observability, Dockerfile, atau snapshot tanpa
   mengubah `CHANGELOG.md`. Berkas yang dipindahkan dihitung dengan jalur lama dan barunya (`git diff --no-renames`).
2. **Langsung di GCP** (darurat, *rollback*): catat di `CHANGELOG.md` pada hari yang sama, lalu samakan `dev`.
3. **Setelah setiap perubahan yang ter-*deploy*:** jalankan `--check`, catat perbedaannya, lalu `--write` dan commit
   snapshot bersama entri changelog. *Deploy* CI dari `dev` mengganti tag dan digest image; itu juga perubahan yang
   dicatat.
