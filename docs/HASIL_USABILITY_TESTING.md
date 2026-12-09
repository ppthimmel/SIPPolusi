# Laporan usability testing SIPPolusi

**Issue:** [#114](https://github.com/ppthimmel/SIPPolusi/issues/114)  
**Pelaksanaan:** 29–30 November 2026  
**Rekap:** 1 Desember 2026  
**Sampel:** 4 peserta

## Ringkasan

Empat peserta menyelesaikan UTL-01 tanpa bantuan (4/4 atau 100%), melampaui target ≥80%.
Rata-rata System Usability Scale (SUS) adalah 90/100, melampaui target ≥68.
UTL-02 mempunyai penyelesaian tanpa bantuan paling rendah (2/4). Pada UTL-05 yang
dilaksanakan, peserta diminta menjelaskan keyakinan terhadap estimasi berdasarkan informasi pada layar.
Untuk issue #114, cakupan UTL-05 dipersempit pada aspek ketidakpastian melalui pemahaman
informasi confidence tersebut. Pengujian ini belum menguji pemahaman kondisi data tidak
mutakhir atau fallback, yang ditindaklanjuti pada [#127](https://github.com/ppthimmel/SIPPolusi/issues/127). Keputusan cakupan untuk issue #114 dicatat pada [komentar issue](https://github.com/ppthimmel/SIPPolusi/issues/114#issuecomment-7303106018).

Temuan ini bersifat deskriptif untuk empat peserta pejalan kaki dan kondisi yang diuji.
Sampel kecil membatasi kekuatan uji dan generalisasi, sehingga diperlukan peserta lebih
banyak untuk analisis inferensial yang memadai.
Status dan waktu berasal dari catatan assessor. Detail sebagian bantuan belum tercatat.

## Tujuan, peserta, dan pelaksanaan

Pengujian menilai kemampuan peserta mencari rute rendah paparan, memahami perbandingan,
menggunakan preferensi dan heatmap, memahami informasi keyakinan estimasi, dan memulihkan
diri dari kesalahan masukan. Target rekrutmen adalah 5 peserta, terealisasi 4.
Seluruh peserta aktif berjalan di luar ruangan di Jakarta dalam satu bulan terakhir.
Keempatnya melaporkan berjalan hampir setiap hari dan menggunakan Google Maps.
Tujuan perjalanan yang dilaporkan mencakup transportasi umum, keperluan sehari-hari,
olahraga atau rekreasi, dan perjalanan kerja. Durasi yang dilaporkan bervariasi:
dua peserta 10–19 menit, satu kurang dari 10 menit, dan satu bervariasi. Tidak ada
peserta yang tercatat menggunakan sepeda sebagai moda yang sering digunakan.

Sesi dimoderasi melalui Google Meet. Assessor mencatat karakteristik dan hasil tugas
melalui form awal; peserta mengisi SUS, pertanyaan kebermanfaatan, dan perbandingan
alternatif pada form akhir. Spreadsheet dipakai untuk merekap respons, Google Docs
untuk protokol, dan Google Drive untuk tangkapan layar alternatif. Protokol
menetapkan tampilan ponsel sebagai antarmuka utama, skenario asal dan tujuan
yang ditentukan peneliti, serta instruksi tanpa demonstrasi penyelesaian.
Identitas responden dan jawaban individual tidak disalin ke laporan ini.

**Tampilan yang dipakai.** Menurut moderator sesi (RunningPie; dicatat di
[review PR #136](https://github.com/ppthimmel/SIPPolusi/pull/136)), 3 peserta memakai
tampilan desktop dan 1 peserta memakai tampilan ponsel, berbeda dari protokol yang
menetapkan ponsel sebagai antarmuka utama.

Protokol merencanakan versi frontend, model, jaringan jalan, dan konfigurasi yang sama
di seluruh sesi. Nomor versi atau commit aktual untuk sesi tidak tercatat dalam
bukti yang tersedia di laporan ini, sehingga kesamaan versi belum dapat diverifikasi.
Menurut [review PR #126](https://github.com/ppthimmel/SIPPolusi/pull/126#discussion_r4749889263),
riwayat Cloud Run menunjukkan frontend `frontend-00014-xvj` dan cache API
`cache-api-00020-4xr` (commit `e180d1c`) dari 29 November pukul 14.11 WIB
hingga 30 November. Sebelumnya, pada 29 November pukul 13.41–14.11 WIB,
revisinya `frontend-00013-8p2` dan `cache-api-00019-g9l` (commit `511575a`),
dan sebelum itu `frontend-00012-qsz` dan `cache-api-00018-j6g` (commit `d3df86b`).
Waktu mulai setiap sesi belum dicocokkan dengan riwayat ini, dan versi model,
jaringan jalan, serta konfigurasi tiap sesi belum terverifikasi.

## Skenario dan hasil tugas

Status adalah yang dicatat assessor: selesai tanpa bantuan, selesai dengan bantuan,
atau tidak selesai. Persentase tanpa bantuan menggunakan jumlah status yang tercatat
untuk setiap tugas sebagai pembagi. Waktu diukur dalam detik sejak peserta mulai
hingga tugas selesai atau dihentikan; waktu dengan bantuan tetap disertakan.
Q1 dan Q3 dihitung dengan kuartil inklusif Google Sheets, dan IQR = Q3 − Q1.

| ID | Tugas yang diuji | Tanpa bantuan | Dengan bantuan | Tidak selesai | Median detik | Q1–Q3 detik | IQR |
|---|---|---:|---:|---:|---:|---:|---:|
| UTL-01 | Mencari dan mengenali rekomendasi rute rendah paparan | 4/4 (100%) | 0/4 | 0/4 | 47,5 | 24,75–67,25 | 42,5 |
| UTL-02 | Memahami trade-off paparan dan waktu antar-rute | 2/4 (50%) | 2/4 | 0/4 | 101,5 | 86,75–110,5 | 23,75 |
| UTL-03 | Mengubah preferensi dan mencari ulang | 4/4 (100%) | 0/4 | 0/4 | 79 | 63,25–89,75 | 26,5 |
| UTL-04 | Membuka dan memanfaatkan heatmap | 3/4 (75%) | 1/4 | 0/4 | 37 | 28–41,25 | 13,25 |
| UTL-05 | Memahami keyakinan estimasi dari informasi pada layar | 3/4 (75%) | 1/4 | 0/4 | 67,5 | 46–96 | 50 |
| UTL-06 | Memulihkan diri dari kesalahan masukan tujuan | 3/4 (75%) | 1/4 | 0/4 | 137 | 97,5–162,5 | 65 |

Setiap tugas memiliki empat status dan empat waktu. Target UTL-01 ≥80% **tercapai**
berdasarkan 4/4 peserta tanpa bantuan. Penyelesaian tanpa bantuan tidak berarti bebas
dari kesalahan: pada UTL-02 satu peserta awalnya salah membaca arah trade-off dan
memperbaikinya sendiri.

### Kesalahan dan bantuan yang tercatat

| Tugas | Peserta dengan catatan kesalahan | Ringkasan kesalahan | Status dengan bantuan | Ringkasan bantuan |
|---|---:|---|---:|---|
| UTL-01 | 0 | Tidak ada catatan | 0 | — |
| UTL-02 | 2 | Salah membaca arah trade-off lalu pulih sendiri; terlalu fokus pada peta dan melewatkan drawer | 2 | Satu catatan mengarahkan ke informasi di drawer; rincian bantuan lainnya tidak tercatat |
| UTL-03 | 0 | Tidak ada catatan | 0 | — |
| UTL-04 | 0 | Tidak ada catatan | 1 | Petunjuk untuk memperkecil zoom dan menggeser peta |
| UTL-05 | 0 | Tidak ada catatan | 1 | Petunjuk lokasi informasi di drawer |
| UTL-06 | 1 | Kurang memahami pesan kesalahan | 1 | Penjelasan batas cakupan area Jakarta |

Jumlah pada kolom kesalahan adalah jumlah peserta dengan catatan, bukan jumlah kejadian.
Tanda kosong atau '-' pada sumber berarti tidak ada rincian yang tercatat, bukan bukti
bahwa tidak ada kesalahan atau bantuan. Hasil UTL-05 dibatasi pada informasi keyakinan
estimasi yang diperlihatkan. Kondisi fallback dan data belum mutakhir yang tercantum
dalam rancangan awal masih perlu diuji secara terpisah pada [#127](https://github.com/ppthimmel/SIPPolusi/issues/127).

Menurut [review PR #126](https://github.com/ppthimmel/SIPPolusi/pull/126#discussion_r4749889257),
confidence pada produksi selama pengujian berada di kategori rendah (< 0,4):
pipeline membatasi confidence IDW pada 0,39 dan distribusi Data Worker pada
28 November pukul 21.35 UTC mencatat 372.069 dari 372.069 nilai di bawah 0,4.
Ketika seluruh area bernilai rendah, frontend menampilkan catatan pada legenda,
bukan arsiran pembeda. Oleh karena itu, UTL-05 hanya mengukur pemahaman kondisi
seluruh area rendah, bukan pemahaman confidence sedang atau tinggi maupun area
rendah yang dibedakan dari area lainnya.

## SUS dan kebermanfaatan informasi

SUS terdiri dari 10 butir skala 1–5. Untuk butir ganjil, kontribusi = respons − 1;
untuk butir genap, kontribusi = 5 − respons. Jumlah kontribusi dikalikan 2,5.
Empat skor adalah 80; 90; 92,5; dan 97,5, dengan rata-rata **90/100**.
Target rata-rata ≥68 **tercapai** untuk sampel ini.

| Aspek kebermanfaatan | Distribusi skor 1–5 | Median | Rata-rata |
|---|---|---:|---:|
| Perbandingan rute | 1: 0; 2: 1; 3: 0; 4: 2; 5: 1 | 4 | 3,75 |
| Heatmap | 1: 0; 2: 0; 3: 0; 4: 0; 5: 4 | 5 | 5 |
| Confidence score dan trade-off waktu–paparan | 1: 0; 2: 0; 3: 1; 4: 1; 5: 2 | 4,5 | 4,25 |

Pertanyaan terakhir menggabungkan confidence score dan trade-off, sehingga penilaian
untuk kedua informasi tidak dapat dipisahkan. Jawaban terbuka menyoroti kegunaan
visualisasi heatmap dan perbandingan paparan. Masukan lain mencakup pemilihan lokasi,
pencarian nama tempat, dan kebutuhan perjalanan multimoda. Masukan tersebut merupakan
umpan balik peserta pada versi yang diuji, bukan pernyataan bahwa kemampuan tersebut
tidak tersedia pada versi repository saat ini.

## Perbandingan weighted A* dan MORL

Evaluasi konfigurasi menggunakan dua tangkapan layar berlabel netral. Setiap peserta
menilai kedua alternatif, dengan urutan diseimbangkan: dua melihat WAS lebih dahulu,
dua melihat MORL lebih dahulu. Titik awal, titik akhir, dan time window sama.
[Catatan perubahan evaluasi](EVALUASI_MODEL_RUTE_USABILITY.md) mendeskripsikan
rancangan dua solver dengan data polusi dan acuan pembanding yang sama.
Dibanding rancangan awal tiga konfigurasi, evaluasi yang dilaksanakan difokuskan pada
weighted A* (WAS) sebagai baseline dan MORL.

Menurut [review PR #126](https://github.com/ppthimmel/SIPPolusi/pull/126#pullrequestreview-6125877822),
riwayat revisi cache API pada 28 November pukul 20.44–22.50 WIB sesuai dengan
pergantian solver yang direncanakan dalam prosedur. Riwayat tersebut belum
memastikan waktu pengambilan kedua tangkapan layar atau membuktikan bahwa Data
Worker dijeda dan `ROUTE_SOLVER_FALLBACK=none` diterapkan saat pengambilan.
Kesetaraan data polusi dan konfigurasi tersebut masih perlu diverifikasi.

Menurut moderator sesi (RunningPie; dicatat di
[review PR #136](https://github.com/ppthimmel/SIPPolusi/pull/136)), tangkapan layar MORL berasal dari paket yang dibekukan di GCP, yaitu *fixed-preference set*
(`morl-route-policy:1`, `multi-policy-bike-v1` pada
[manifest rilis](devops/freeze/release-manifest.md)). Laporan Tahap 4 masih menyebut policy
terskalarisasi.

Kedua tangkapan layar menunjukkan perjalanan sepeda dari Monumen Nasional ke Stasiun LRT
Halim. Angka berikut terbaca pada gambar:

| Rute | Waktu | Jarak | Paparan (indeks·menit) | Selisih paparan dan waktu terhadap rute tercepat |
|---|---:|---:|---:|---|
| WAS, rendah paparan | 63 menit | 15,8 km | 149,1 | −2,6%, 8 menit lebih lama |
| MORL, rendah paparan | 62 menit | 15,7 km | 152,3 | −0,4%, 7 menit lebih lama |
| Rute tercepat (sama pada kedua gambar) | 55 menit | 13,9 km | 153,0 | — |

Selisih −0,4% adalah angka pada gambar. Dari paparan yang sudah dibulatkan (152,3 dan
153,0) hasilnya 0,46%; selisih sebelum pembulatan dapat berada di antara 0,39% dan 0,52%.

Rute tercepat dan paparannya sama pada kedua gambar. Ini sesuai dengan data polusi yang
sama, tetapi bukan bukti bahwa seluruh konfigurasinya sama.

| Penilaian | WAS | MORL |
|---|---:|---:|
| Rata-rata kebermanfaatan informasi (1–5) | 5,00 | 4,75 |
| Rata-rata penerimaan trade-off (1–5) | 5,00 | 4,25 |
| Dipilih sebagai alternatif paling bermanfaat | 3/4 | 1/4 |

Pada skenario yang ditampilkan, WAS menghasilkan trade-off yang lebih disukai oleh
mayoritas peserta. Pilihan ini merupakan penilaian terhadap alternatif yang ditampilkan,
bukan bukti bahwa WAS selalu unggul untuk semua pasangan asal–tujuan, waktu, preferensi,
atau populasi. Penilaian dua alternatif berasal dari peserta yang sama dan tidak
diperlakukan sebagai sampel independen. Dengan empat peserta, hasil dilaporkan secara
deskriptif tanpa klaim signifikansi statistik.

## Tindak lanjut yang disarankan

1. Evaluasi keterlihatan drawer dan penjelasan perbedaan waktu serta paparan, terutama
   karena dua peserta UTL-02 membutuhkan bantuan.
2. Tinjau pesan kesalahan dan petunjuk pemulihan untuk titik di luar cakupan atau yang
   tidak dapat dipetakan ke jaringan jalan, lalu uji kembali.
3. Lakukan skenario terpisah untuk pemahaman data tidak mutakhir dan fallback.
4. Pada pengujian berikutnya, catat versi frontend dan backend, model serta konfigurasi
   yang digunakan, dan isi detail setiap bantuan untuk memudahkan reproduksi.
5. Perluas jumlah dan ragam partisipan serta pasangan perjalanan sebelum menarik
   kesimpulan umum tentang pengguna atau perbandingan solver.

## Sumber dan keterbatasan akses

- [Protokol dan skenario](https://docs.google.com/document/d/1nj5_fDnZejIHRsgcYuBj680PC5inLkdDby8liH7MbQk/edit)
- [Editor form internal](https://docs.google.com/forms/d/1kkvPyN-IAhz_0RqoPkGPR1qIaLUL__JUzFtCPh7Jk6I/edit#response=ACYDBNi_438mij396f-jlpnHS7LaDDhi9_vzbwl5pSMTzq8cLWWvnX0OHJKgqt907o-JPJk)
- [Editor form eksternal](https://docs.google.com/forms/d/1T6qTP38szLblgw1UTC7JeZHXMVpJ-RmQt1z_94PoGlk/edit#responses)
- [Rekap tugas dan respons form awal](https://docs.google.com/spreadsheets/d/1n8WKKFAjv9j3F6ESGl-OG1wMOTJbAGUgcxqnjbbcjG0/edit?gid=1790870617#gid=1790870617)
- [Respons form akhir dan perbandingan](https://docs.google.com/spreadsheets/d/1Hm2O5OrFIv7zhZpEQBF5FXUR1BGJXDMY2r-nCc1cqRc/edit?gid=398932089#gid=398932089)
- Tangkapan layar [WAS](https://drive.google.com/file/d/1zyTSEa_UpuoCUQosCOtWG20hbT-1u5qC/view?usp=drive_link) dan [MORL](https://drive.google.com/file/d/1m_Xsox3HhvDBK7wzM3BKR9bkksrQfe9P/view?usp=drive_link)

Tautan editor form, spreadsheet, dan dokumen sumber mengikuti izin akses masing-masing dan dapat
memuat data pribadi. Hasil agregat disajikan di atas agar laporan tetap dapat dibaca
tanpa mengakses respons mentah. Laporan ini tidak mengubah izin berbagi sumber.
