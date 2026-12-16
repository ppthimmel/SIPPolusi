# Laporan lanjutan usability testing SIPPolusi

**Laporan awal:** [hasil usability testing, 29–30 November 2026](HASIL_USABILITY_TESTING.md)  
**Gelombang kedua:** 12–13 Desember 2026  
**Rekap gabungan:** 16 Desember 2026  
**Sampel:** 8 peserta, masing-masing 4 per gelombang

## Ringkasan

Sebanyak 8/8 peserta (100%) menyelesaikan UTL-01 tanpa bantuan, memenuhi target
≥80%. Rata-rata System Usability Scale (SUS) adalah 87,5/100, memenuhi target ≥68.
UTL-02, UTL-05, dan UTL-06 masing-masing diselesaikan tanpa bantuan oleh 5/8 peserta
(62,5%). Hasil bersifat deskriptif dan berlaku untuk peserta dan kondisi yang diuji.
Ukuran sampel kecil membatasi generalisasi dan ketelitian analisis inferensial.

Laporan ini melengkapi laporan awal dan mempertahankan hasil empat peserta pertama
sebagai catatan historis. Rekap di bawah menggunakan data dari kedua gelombang.
UTL-05 dibatasi pada pemahaman informasi confidence sebagai aspek ketidakpastian,
sesuai keputusan cakupan [issue #114](https://github.com/ppthimmel/SIPPolusi/issues/114).
Pemahaman data tidak mutakhir dan fallback tetap ditindaklanjuti pada
[issue #127](https://github.com/ppthimmel/SIPPolusi/issues/127).

## Peserta dan kondisi pengujian

Rencana awal rekrutmen adalah 5 peserta, dengan realisasi awal 4 orang. Empat peserta
tambahan direkrut untuk gelombang kedua, sehingga totalnya 8. Seluruh peserta
melaporkan berjalan kaki sebagai moda yang sering digunakan dan menggunakan Google
Maps. Enam melaporkan berjalan hampir setiap hari, dua lainnya 2–4 hari per minggu.

Menurut catatan moderator pada laporan awal, gelombang pertama melibatkan tiga peserta
dengan tampilan desktop dan satu dengan tampilan ponsel. Menurut peneliti, seluruh
peserta gelombang kedua memakai laptop. Totalnya adalah 7 desktop/laptop dan 1
ponsel. Ini berbeda dari protokol awal yang menetapkan tampilan ponsel sebagai
antarmuka utama. Hasil gabungan terutama menggambarkan penggunaan desktop/laptop
dan tidak cukup untuk membandingkan kinerja antarperangkat.

Commit deployment gelombang kedua [`338e32c`](https://github.com/ppthimmel/SIPPolusi/commit/338e32c6b022656844d862937e95e0f238af42da)
mencatat frontend dari `e180d1c` (revisi `frontend-00014-xvj` pada gelombang
pertama) dan komponen lain dari `fdea019`. Basis tersebut sudah mencakup perubahan
confidence berbasis galat LOSO dan PM2.5 IDW p=1 dalam PR #123. Commit ini tidak
membuktikan revisi Cloud Run, backend, model, atau konfigurasi aktual pada tiap sesi.
Menurut peneliti, URL dan skenario UTL-05 tetap sama. URL pengujian:
[aplikasi dengan lokasi simulasi Monas](https://sippolusi.cloud.run/?lokasi=monas&simulasi=normal).
Menurut peneliti, URL tersebut adalah alamat custom untuk frontend; mekanisme pemetaan
ke alamat layanan Cloud Run dalam snapshot belum diverifikasi. Kedua gelombang
dimoderasi jarak jauh melalui Google Meet. Nomor revisi tiap sesi dan pencocokan waktu sesi terhadap riwayat deployment belum
diverifikasi secara independen. Riwayat dan keterbatasan versi pada gelombang pertama
tetap dijelaskan dalam laporan awal. Kondisi data aktual saat pengujian tidak
disimpulkan hanya berdasarkan kesamaan versi.

Menurut peneliti, kedua gelombang memakai antarmuka lama dengan slider preferensi
sebelum tiga opsi rute diperkenalkan. Riwayat GCP menunjukkan rollback frontend,
sementara job data-worker tetap menggunakan konfigurasi PM2.5 `idw-p1-k0` dan NO2
`production`, selaras dengan metode confidence berbasis galat yang lebih baru.
Log job pada 12 Desember pukul 12.25 UTC serta 13 Desember pukul 09.25 dan
13.24 UTC masing-masing mencatat 372.069 segmen:
371.919 berkategori sedang (0,4–<0,7), 150 rendah (<0,4), dan tidak ada yang tinggi.
Ini bertentangan dengan laporan peneliti bahwa kondisi gelombang kedua seluruhnya
rendah. Distribusi job bukan rekaman layar setiap sesi, sehingga kategori yang
benar-benar dilihat tiap peserta belum dipastikan. Bukti kondisi seluruh area rendah
pada gelombang pertama tidak dapat digeneralisasi ke gelombang kedua. Tugas ini tidak
menguji kondisi fallback atau data tidak mutakhir.

Pemeriksaan GCP dilakukan secara baca saja melalui `gcloud`: eksekusi
`data-worker-9sp4d` pada 13 Desember memakai image dengan digest
`sha256:76a047c3c609912e0a7afd338b5051255cb5e344a2af5debe9743342d0e48a80`;
log `trigger_downscale_inference` mencatat jumlah dan sumber model di atas. Digest
historis tersebut tidak lagi memiliki tag commit yang tersedia di Artifact Registry.

## Hasil tugas gabungan

Status dan waktu berasal dari form assessor. Persentase tanpa bantuan menggunakan
jumlah status yang tercatat per tugas. Waktu dalam detik mencakup peserta dengan dan
tanpa bantuan; kuartil menggunakan metode inklusif Google Sheets. Waktu dicatat
dengan presisi berbeda oleh assessor; beberapa mencakup pecahan detik, misalnya
42,13 dan 14,68 detik. Nilai desimal tetap digunakan dalam perhitungan kuartil
dan IQR sebelum hasil pada tabel dibulatkan menjadi dua angka desimal.

| ID | Skenario | Tanpa bantuan | Dengan bantuan | Tidak selesai | Median (detik) | Q1–Q3 (detik) | IQR |
|---|---|---:|---:|---:|---:|---:|---:|
| UTL-01 | Mencari rute rendah paparan | 8/8 (100%) | 0/8 | 0/8 | 56 | 39,10–67,25 | 28,15 |
| UTL-02 | Memahami trade-off rute | 5/8 (62,5%) | 3/8 | 0/8 | 75 | 42–100,25 | 58,25 |
| UTL-03 | Mengubah preferensi | 7/8 (87,5%) | 1/8 | 0/8 | 24 | 9,25–76,5 | 67,25 |
| UTL-04 | Memanfaatkan heatmap | 6/8 (75%) | 2/8 | 0/8 | 32,5 | 15–41,25 | 26,25 |
| UTL-05 | Memahami informasi confidence | 5/8 (62,5%) | 3/8 | 0/8 | 52 | 33,67–79,5 | 45,83 |
| UTL-06 | Memulihkan kesalahan masukan | 5/8 (62,5%) | 3/8 | 0/8 | 76,5 | 49,5–125,5 | 76 |

Setiap tugas memiliki delapan catatan status dan delapan catatan waktu. Secara
deskriptif, penyelesaian tanpa bantuan pada gelombang pertama dan kedua berturut-turut
adalah: UTL-01 4/4 dan 4/4; UTL-02 2/4 dan 3/4; UTL-03 4/4 dan 3/4;
UTL-04 3/4 dan 3/4; UTL-05 3/4 dan 2/4; UTL-06 3/4 dan 2/4.
Perbedaan ini tidak cukup untuk menyimpulkan pengaruh waktu pengujian atau perangkat.

### Kesalahan, bantuan, dan adaptasi

| Tugas | Peserta dengan catatan kesalahan | Status dengan bantuan | Ringkasan observasi dan bantuan yang dicatat |
|---|---:|---:|---|
| UTL-01 | 0 | 0 | Tidak ada catatan kesalahan atau bantuan |
| UTL-02 | 2 | 3 | Salah membaca arah trade-off lalu pulih sendiri; perhatian tertuju pada peta dan informasi di drawer terlewat; satu petunjuk mengarahkan ke drawer |
| UTL-03 | 0 | 1 | Rincian bantuan tidak tercatat |
| UTL-04 | 0 | 2 | Salah satu bantuan mengarahkan peserta memperkecil zoom dan menggeser peta; rincian bantuan lain tidak tercatat |
| UTL-05 | 0 | 3 | Petunjuk lokasi informasi di drawer atau area sebelah kiri; rincian satu bantuan tidak tercatat |
| UTL-06 | 1 | 3 | Satu peserta kurang memahami pesan galat; bantuan yang tercatat menjelaskan cakupan Jakarta atau mengarahkan peserta mencoba titik di tengah waduk; rincian bantuan lain tidak tercatat |

Jumlah catatan kesalahan menghitung peserta dengan sel catatan terisi, bukan jumlah
kejadian. Sel kosong atau '-' tidak membuktikan tidak ada kesalahan atau bantuan.

Parameter lokasi pada URL mensimulasikan posisi pengguna dan tidak selalu menjadi
titik asal rute. Titik asal pada sesi berikut tidak tercatat dengan jelas.
Pada satu sesi UTL-02 gelombang kedua, assessor mengubah tujuan ke Monas **saat
tugas berlangsung** karena rute yang semula dipilih tidak menghasilkan alternatif
yang dapat dibandingkan. Menurut peneliti, ini merupakan adaptasi skenario agar
tugas perbandingan trade-off dapat dilakukan. Status di form tetap dicatat selesai
tanpa bantuan. Intervensi ini dicatat terpisah dari petunjuk penyelesaian dan
membatasi keterbandingan kondisi tugas dengan peserta lain.

## SUS dan kebermanfaatan

Skor SUS yang tercatat untuk delapan peserta adalah 77,5; 80; 87,5; 87,5; 87,5;
90; 92,5; dan 97,5. Rata-ratanya **87,5/100**, memenuhi target ≥68. Skor dihitung
dari sepuluh butir: respons ganjil dikurangi 1, respons genap dikurangi dari 5,
kemudian jumlahnya dikalikan 2,5.

| Aspek kebermanfaatan | Distribusi skor 1–5 | Median | Rata-rata |
|---|---|---:|---:|
| Perbandingan rute | 1: 0; 2: 1; 3: 1; 4: 5; 5: 1 | 4 | 3,75 |
| Heatmap | 1: 0; 2: 1; 3: 0; 4: 1; 5: 6 | 5 | 4,5 |
| Confidence score dan trade-off waktu–paparan | 1: 0; 2: 1; 3: 2; 4: 3; 5: 2 | 4 | 3,75 |

Pertanyaan terakhir menggabungkan confidence dan trade-off, sehingga hasilnya tidak
bisa dipisahkan per aspek. Jawaban terbuka mengapresiasi perbandingan rute, waktu,
dan paparan. Dua respons baru menyebut confidence sulit dipahami atau manfaatnya
kurang jelas. Masukan lain menyangkut prioritas perjalanan seimbang dan petunjuk
audio navigasi. Respons tersebut menggambarkan pengalaman peserta pada sesi yang diuji.

## Perbandingan weighted A* dan MORL

Peneliti mengonfirmasi seluruh delapan peserta melihat gambar WAS dan MORL yang
sama. Setiap peserta menilai kedua alternatif berlabel netral; empat peserta melihat
WAS terlebih dahulu dan empat melihat MORL terlebih dahulu. Karakteristik rute
pada gambar dan batasan verifikasi konfigurasi pengambilan gambar dijelaskan dalam
[laporan awal](HASIL_USABILITY_TESTING.md#perbandingan-weighted-a-dan-morl).

| Penilaian | WAS | MORL |
|---|---:|---:|
| Rata-rata kebermanfaatan informasi (1–5) | 4,50 | 4,625 |
| Rata-rata penerimaan trade-off (1–5) | 4,25 | 3,50 |
| Dipilih sebagai alternatif paling bermanfaat | 6/8 | 2/8 |

Jumlah pilihan ditentukan dari pilihan A/B dan label model pada respons masing-masing,
bukan dari preferensi terhadap rute tercepat atau terbersih dalam tiap gambar.
WAS lebih sering dipilih dan memperoleh rata-rata penerimaan trade-off lebih tinggi
untuk skenario ini, sedangkan rata-rata kebermanfaatan informasinya sedikit lebih
tinggi untuk MORL. Pengamatan berpasangan dan sampel kecil ini tidak membuktikan
keunggulan umum satu solver di semua kondisi.

## Tindak lanjut

1. Tinjau keterlihatan informasi trade-off dan confidence, termasuk penjelasan manfaat
   confidence, lalu uji kembali dengan peserta.
2. Tinjau pesan galat dan petunjuk pemulihan UTL-06, termasuk kasus titik di luar
   jaringan jalan atau cakupan.
3. Lanjutkan pengujian data tidak mutakhir dan fallback melalui
   [issue #127](https://github.com/ppthimmel/SIPPolusi/issues/127).
4. Catat versi dan konfigurasi tiap sesi serta detail seluruh bantuan. Dokumentasikan
   perubahan skenario ketika pilihan asal–tujuan tidak menghasilkan alternatif.
5. Tambah peserta dengan tampilan ponsel dan perbanyak skenario sebelum membandingkan
   perangkat atau menarik kesimpulan yang lebih luas.

## Sumber

- [Laporan gelombang pertama](HASIL_USABILITY_TESTING.md)
- [Protokol dan skenario](https://docs.google.com/document/d/1nj5_fDnZejIHRsgcYuBj680PC5inLkdDby8liH7MbQk/edit)
- [Rekap tugas dan respons form awal](https://docs.google.com/spreadsheets/d/1n8WKKFAjv9j3F6ESGl-OG1wMOTJbAGUgcxqnjbbcjG0/edit?gid=1790870617#gid=1790870617)
- [Respons form akhir dan perbandingan](https://docs.google.com/spreadsheets/d/1Hm2O5OrFIv7zhZpEQBF5FXUR1BGJXDMY2r-nCc1cqRc/edit?gid=398932089#gid=398932089)
- Gambar [WAS](https://drive.google.com/file/d/1zyTSEa_UpuoCUQosCOtWG20hbT-1u5qC/view?usp=drive_link) dan [MORL](https://drive.google.com/file/d/1m_Xsox3HhvDBK7wzM3BKR9bkksrQfe9P/view?usp=drive_link)

Sumber mengikuti izin akses masing-masing dan respons mentah dapat memuat data pribadi.
