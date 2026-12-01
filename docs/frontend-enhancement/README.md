# Frontend Enhancement (issue #113)

Perbaikan UI/UX antarmuka rute ([issue #113](https://github.com/ppthimmel/SIPPolusi/issues/113), PR
[#119](https://github.com/ppthimmel/SIPPolusi/pull/119)): copywriting, penyajian status pemrosesan, tampilan, dan
responsivitas mobile. Branch `frontend-enchancement`. Dokumen ini disusun per putaran; putaran yang lebih baru
bisa mengganti hal di putaran sebelumnya, dan itu ditandai *diganti, lihat …* di baris lamanya.

| Bagian | Isi | Commit |
|---|---|---|
| 1–9 | Putaran pertama: dua bahasa, tampilan, isian, status, galat, hasil, rincian, legenda, mobile | `647338e` |
| 10 | Putaran kedua: pola Google Maps, peta vektor, landmark, navigasi, popup "Tentang indeks" | `31decc3` … `c98203d` |
| 11 | Putaran ketiga: kotak selisih, keyakinan, skeleton heatmap, kunci navigasi, saran di luar Jakarta | `ada3295` |
| 12 | Logo, layar pembuka, animasi, keluar rute, penanda posisi sesuai moda | `7ce5370` dan sesudahnya |
| 13 | Perubahan dari tinjauan tim: batas Jakarta sungguhan, peringatan GPS, dan lainnya | `c0583bb` |
| 14 | Tanggapan atas review PR #119 | `32ab844` |
| 15 | Satuan di legenda, penjelasan angka paparan (ⓘ), keyakinan di baris sendiri, lapisan pemuatan heatmap | `51ca9f7` |
| 16 | Tanggapan atas review kedua PR #119; lokasi saya di atas lembar bawah | `0c6ef24`, `fefd8b2` |
| 17 | Tanggapan atas review ketiga PR #119: pop-up persetujuan privasi, disclaimer ⓘ di hasil rute, gelembung ⓘ tertutup | `0b55257` dan sesudahnya |
| 18 | Putaran keempat (branch `frontend-enhancement-2`): tiga pilihan rute menggantikan slider prioritas, weighted A* sebagai model rute bawaan, mask mengikuti batas Jakarta | commit ini |
| — | Yang dihapus dan menyentuh kebutuhan desain; alat bantu pengembangan; cara menjalankan; verifikasi | |

Dokumen ini mencatat setiap perubahan beserta alasannya. Kontrak API tidak berubah (`POST /v1/routes`,
`GET /v1/exposure-surface`, `/v1/geocode/*`); `contract.test.ts` tetap lulus, dan Backend tidak disentuh.

**Prinsip yang dipakai**

1. **Satu hal penting per layar.** Yang tidak dibutuhkan untuk mengambil keputusan rute disembunyikan atau
   dilipat, bukan dihapus dari aplikasi.
2. **Bahasa sehari-hari.** Pesan menyebut apa yang terjadi dan apa yang bisa dilakukan, tanpa istilah teknis
   atau kode server.
3. **Pola yang sudah dikenal.** Tata letak daftar rute, tombol hapus, dan pemilih moda mengikuti aplikasi peta
   yang umum dipakai, supaya pengguna tidak perlu belajar ulang.
4. **Aksesibilitas tidak dikorbankan.** Teks yang dihilangkan dari layar tetap tersedia untuk pembaca layar
   bila ia satu-satunya petunjuk; target sentuh mengikuti WCAG.

---

## 1. Dua bahasa: Indonesia dan Inggris

**Perubahan.** Tombol **ID | EN** di kepala panel. Semua teks antarmuka tersedia dalam dua bahasa, termasuk label
untuk pembaca layar, pesan galat, petunjuk navigasi, dan legenda. Pilihan disimpan di peramban (`localStorage`)
dan layar langsung digambar ulang tanpa memuat ulang; rute, hasil, dan navigasi yang sedang berjalan tetap.
Format angka dan jam ikut bahasa: `34,8` / `12.00 WIB` (ID) dan `34.8` / `12:00 WIB` (EN).

**Alasan.** Pengguna Jakarta tidak semuanya berbahasa Indonesia (pekerja dan pelajar asing, wisatawan), dan
dokumen penelitian ditinjau juga dalam bahasa Inggris. Bahasa Indonesia tetap bawaan.

**Batasan.** Teks yang dikirim Backend (pesan galat server, `metadata.disclaimer`) tampil apa adanya. Pesan galat
yang tampil ke pengguna kini ditulis Frontend sendiri (lihat bagian 5), jadi hal ini jarang terlihat.

**Berkas.** [`i18n.ts`](../../src/frontend/src/i18n.ts) (fungsi `tr("indo", "english")`, atribut `data-en` di
`index.html`), pemanggilan `tr()` di semua modul tampilan.

## 2. Tampilan umum

| Perubahan | Alasan |
|---|---|
| Font Roboto untuk seluruh antarmuka; warna kertas hangat dan hijau tua dipertahankan (*palet diganti, lihat 10.2*) | Satu keluarga huruf yang mudah dibaca di layar kecil. Palet lama sudah menjadi identitas aplikasi dan hijau dekat dengan makna "udara bersih" |
| Pemilih moda (Jalan kaki / Sepeda) menjadi tombol pil di atas kolom asal-tujuan | Moda menentukan rute; meletakkannya paling atas seperti panel arah pada aplikasi peta membuat urutan isian alami: moda → dari → ke |
| Simbol titik di dalam kolom: lingkaran gelap untuk asal, pin merah tua untuk tujuan; label "Asal/Tujuan" hanya untuk pembaca layar | Warna dan bentuknya mengikuti penanda di peta (titik gelap, pin merah tua), jadi kolom dan penanda terhubung tanpa teks tambahan |
| Judul "Mau ke mana?" dan teks pengantar disembunyikan dari layar (tetap ada untuk pembaca layar sebagai judul utama halaman) | Panel lebih pendek; isian langsung terlihat tanpa menggulir, terutama di ponsel |
| Penanda asal dan tujuan di peta serta garis rute memakai warna palet yang sama | Konsisten antara panel, legenda, dan peta |

**Berkas.** [`style.css`](../../src/frontend/src/style.css), [`index.html`](../../src/frontend/index.html).

## 3. Isian titik asal dan tujuan

| Perubahan | Alasan |
|---|---|
| Tombol **×** di dalam kolom, muncul hanya bila kolom berisi | Menghapus isian tanpa memilih-hapus teks satu per satu, terutama di ponsel |
| Tombol × berukuran sentuh 44 × 44 px; ikon tetap kecil | WCAG 2.5.5. Ukuran sebelumnya (36 px) lolos batas minimum AA tetapi mudah meleset |
| Tombol × punya nama untuk pembaca layar ("Hapus titik asal"), bisa dicapai dengan Tab, dan mengembalikan kursor ke kolom | Mengikuti pola tombol hapus yang aksesibel (Scott O'Hara, eBay, Atlassian) |
| **Escape** mengosongkan kolom bila daftar saran tertutup; bila terbuka, Escape hanya menutup daftar | Pola combobox WAI-ARIA: Escape menutup popup dulu, mengosongkan isian sebagai langkah opsional berikutnya |
| Galat tidak lagi berkedip saat titik dipilih lewat klik peta | Klik peta memindahkan fokus dari kolom sesaat sebelum titik terisi, sehingga kolom sempat dinilai "kosong". Pindah ke peta atau ke tombol milik kolom itu kini tidak dihitung sebagai meninggalkan kolom; pindah ke kolom lain tetap memeriksa |
| Placeholder "Cari tempat atau klik peta"; petunjuk "ketik koordinat lat, lon" dihapus dari semua pesan | Hampir tidak ada pengguna yang mengetik koordinat. Mengetik koordinat tetap berfungsi, hanya tidak diiklankan |
| Petunjuk "Lengkapi titik asal dan tujuan…" di bawah tombol dihapus | Tombol **Cari rute** sudah nonaktif sampai kedua titik valid, dan galat tampil di kolom masing-masing; petunjuk itu mengulang informasi yang sama |
| Petunjuk "Klik peta untuk memilih titik asal." disembunyikan dari layar, tetap dibacakan pembaca layar | Pengguna yang melihat memahami dari kursor dan penanda; pengguna pembaca layar tidak punya isyarat lain |

**Berkas.** [`main.ts`](../../src/frontend/src/main.ts) (bagian form), [`validation.ts`](../../src/frontend/src/validation.ts),
[`place-combobox.ts`](../../src/frontend/src/place-combobox.ts).

## 4. Status pemrosesan

| Perubahan | Alasan |
|---|---|
| Saat mencari, tombol **Cari rute** menjadi nonaktif dan berisi spinner; baris "Menghitung rute… maksimal 12 detik" dihapus | Status tampil di tempat pengguna baru saja menekan, dan tombol yang nonaktif mencegah pencarian ganda. Batas 12 detik adalah detail teknis yang tidak membantu keputusan |
| "Mencari rute…" tetap diumumkan ke pembaca layar lewat region `aria-live` | Spinner saja tidak terbaca oleh pembaca layar |
| Tombol **Batalkan** tetap ada selama pencarian | Pengguna bisa berhenti bila salah memilih titik |

## 5. Pesan galat

**Perubahan.** Galat dibagi dua:

- **Masalah di sisi sistem** (server mati, waktu habis, data kualitas udara belum tersedia, respons tak terbaca,
  5xx): satu pesan umum, "**Rute belum dapat dicari.** Terjadi kendala saat mencari rute. Coba lagi beberapa saat lagi."
- **Masalah yang bisa diperbaiki pengguna:** hanya langkahnya, misalnya "Geser titik tujuan ke dekat jalan yang
  bisa dilalui", "Pilih titik di dalam wilayah Jakarta", "Coba pindahkan titik atau ganti moda perjalanan".
  Terlalu banyak pencarian: "Tunggu 30 detik, lalu coba lagi."

ID permintaan dan tombol **Coba lagi** dihapus dari kotak galat. Kotak galat bergaya panel abu-abu dengan ikon
berwarna, bukan kotak merah muda. (*Diganti, lihat 10.1: kini hanya satu baris teks merah tanpa kotak dan judul.*)

**Alasan.** Pengguna tidak bisa berbuat apa pun dengan perbedaan "502" dan "504" atau dengan ID permintaan; yang
mereka perlu tahu hanyalah apakah harus mengubah isian atau menunggu. Pesan server (mis. "berjarak lebih dari
200 m dari ruas") tidak ditampilkan karena teknis dan hanya berbahasa Indonesia. Tombol **Cari rute** sudah
berfungsi sebagai "coba lagi". ID permintaan tetap tercatat di log server dan tetap tersedia di objek galat
untuk keperluan pengembangan.

**Berkas.** [`errors.ts`](../../src/frontend/src/errors.ts) dan [`errors.test.ts`](../../src/frontend/src/errors.test.ts).

## 6. Hasil rute

| Perubahan | Alasan |
|---|---|
| Rute tampil sebagai **daftar**: ikon moda, "via Jl. …", waktu tempuh di kanan dan jarak di bawahnya | Pola daftar rute pada aplikasi peta: yang dibandingkan pengguna pertama kali adalah waktu dan jalan yang dilewati |
| Baris yang dipilih diberi garis di kiri, waktunya hijau, dan memuat tombol **Mulai navigasi**; memilih baris lain menonjolkan rute itu di peta (yang lain dipudarkan) | Pilihan pengguna terlihat di panel dan di peta sekaligus |
| Nama jalan "via …" diambil dari reverse geocoding titik tengah setiap rute (endpoint `/v1/geocode/reverse` yang sudah dipakai form, satu permintaan per rute); bila tidak ada nama jalan, baris memakai nama rute | Kontrak rute tidak memuat nama jalan. Satu titik per rute cukup untuk label dan tidak menambah beban berarti |
| Judul "Rute ditemukan" dan chip "Data kualitas udara 22.00 WIB" dihapus dari layar (judul tetap untuk pembaca layar dan fokus) | Daftar rute sudah menyatakan bahwa rute ditemukan; jam data tetap ada di rincian dan legenda |
| Pemberitahuan "Memakai metode cadangan" dan kotak "Sama" (rute rekomendasi = rute tercepat) dihapus | Keduanya menjelaskan proses internal, bukan pilihan bagi pengguna. Bila hanya ada satu rute, daftar cukup satu baris |
| Chip keyakinan ("Keyakinan Rendah · 0,29") dan "Metode cadangan" dihapus dari baris rute | Angka keyakinan tanpa konteks membingungkan dan membuat baris padat. Keyakinan tetap terlihat di peta (area bergaris) dan di kartu ruas pada heatmap |
| Kotak selisih paparan ("−27,5% paparan polutan dibanding rute tercepat") tetap, di atas daftar, bila kedua rute berbeda | Ini nilai utama aplikasi: berapa paparan yang dihindari dengan rute ini |

**Daftar paling banyak berisi dua rute.** Kontrak API hanya mengembalikan rute rendah paparan dan rute tercepat.
Untuk jalan kaki, model rute belum tersedia (model yang terdaftar hanya untuk sepeda), sehingga Backend memakai
rute tercepat dan daftar berisi satu baris. Alternatif lebih dari dua memerlukan perubahan Backend.

**Berkas.** [`results-view.ts`](../../src/frontend/src/results-view.ts), [`route-names.ts`](../../src/frontend/src/route-names.ts),
`selectRoute` di [`map-view.ts`](../../src/frontend/src/map-view.ts).

## 7. Rincian "Sumber data dan versi"

| Perubahan | Alasan |
|---|---|
| Jam data kualitas udara dalam format lengkap: "23 November 2026, 22.00 WIB (GMT+7)" | Format tanggal yang umum; zona waktu dinyatakan dengan selisih GMT agar tidak ambigu bagi pengguna di luar WIB |
| Versi data jalan sebagai tanggal: `jakarta-20261005` → "5 Oktober 2026" | Pengguna tidak perlu membaca kode versi |
| Baris versi model downscaling, ID permintaan, ruas tanpa estimasi, versi model rute, sumber estimasi, sumber rute, dan paragraf penjelasan dihapus | Informasi teknis untuk tim, bukan pengguna; semuanya tetap ada di respons API dan log |
| Baris hak cipta: "© 2026 SIPPolusi · Data jalan © kontributor OpenStreetMap", dengan tautan ke halaman hak cipta OSM (*dipindah ke kaki panel, lihat 10.2*) | Kewajiban atribusi lisensi ODbL OpenStreetMap |

**Berkas.** `detailSection` di [`results-view.ts`](../../src/frontend/src/results-view.ts), `fmtDateTimeWib` dan
`fmtGraphVersionDate` di [`format.ts`](../../src/frontend/src/format.ts).

## 8. Legenda heatmap

**Perubahan.** Urutan baru dari atas: judul "Kualitas udara" dengan jam data di kanan (kuning bila lebih dari
3 jam) → pemilih lapisan (Gabungan / PM2.5 / NO2) → baris status, hanya bila ada masalah → skala warna dengan
satu baris keterangan ("Indeks gabungan · 1,0 = pedoman WHO") → kunci peta dalam satu baris ("Tanpa estimasi",
"Keyakinan rendah") → "Tentang indeks", penjelasan rumus yang dilipat.

**Skala dibuat linear.** Sebelumnya angka 0, 0,5, 1,0, 2,0, 3,0 berjarak sama, sehingga ujung rendah tampak
lebih lebar dari kenyataan. Kini angka berada di posisi sebenarnya (0,5 di 14%, 1,0 di 28%, 2,0 di 57%, 3,0 di
85% lebar), warna diletakkan pada nilainya, nama kelas berada di tengah rentangnya dengan garis pemisah di batas
kelas, dan "Sangat tinggi" (di atas 3,0, tanpa batas atas) mendapat blok sendiri di ujung.

**Alasan.** Legenda lama memuat paragraf penjelasan dan status yang selalu tampil, sehingga skala, hal yang paling
sering dilihat, tenggelam. Peta mewarnai nilai secara linear (`interpolate linear` di MapLibre), jadi skala yang
tidak linear membuat warna di legenda dan di peta berarti nilai yang berbeda.

(*Isi legenda disederhanakan lagi dan "Tentang indeks" menjadi popup, lihat 10.3.*)

**Berkas.** [`legend.ts`](../../src/frontend/src/legend.ts).

## 9. Mobile

| Perubahan | Alasan |
|---|---|
| Panel bawah (bottom sheet) bersudut 28 px dengan pegangan; isian langsung terlihat setelah judul dan petunjuk dihilangkan | Ruang vertikal di ponsel terbatas; peta tetap terlihat di atas panel |
| Target sentuh tombol: × 44 px, tombol peta 44 px, tombol utama 44 px | WCAG 2.5.5 |
| Legenda di ponsel tetap terlipat menjadi satu tombol (kini berlabel "Kualitas udara", lihat 10.3) | Legenda tidak menutupi rute |
| Diperiksa pada lebar 375 × 812 px | Lebar ponsel umum |

## 10. Putaran kedua

Perubahan sesudah commit `647338e`, berdasarkan tinjauan langsung pada aplikasi. Pola acuannya Google Maps.

### 10.1 Panel dan pencarian

| Perubahan | Alasan |
|---|---|
| Hasil rute tampil di bawah isian, panel tidak lagi berganti layar; tombol kembali, baris perjalanan, dan tab moda di hasil dihapus | Isian dan hasil terlihat bersamaan, seperti panel arah pada aplikasi peta; mengubah isian tidak perlu kembali dulu |
| Pencarian tetap hanya saat **Cari rute** ditekan. Pencarian ulang memudarkan rute lama sampai rute baru tiba | Pengguna mengendalikan kapan permintaan dikirim; panel tidak kosong saat menunggu |
| Setiap baris rute punya tombol **Mulai navigasi** sendiri | Rute tercepat juga bisa dinavigasikan tanpa memilihnya dulu |
| Baris rute hanya memuat "via Jl. …", waktu, jarak, dan "Paparan …"; label rute hanya bila ada dua rute; satuan "indeks·menit" dan garis contoh warna dihapus | Baris lebih ringkas; label hanya berguna untuk membedakan dua rute |
| Nilai α/β dan "Prioritas seimbang" dihapus dari layar | Bobot teknis; posisi slider sudah cukup |
| Galat pencarian rute menjadi satu baris teks merah, tanpa kotak dan judul | Sama dengan galat di kolom; pesannya sudah menjelaskan diri |
| Catatan data lama menjadi satu baris: "Estimasi terakhir pukul 21.00 WIB. Kondisi sekarang bisa berbeda." | Informasi yang sama dengan lebih sedikit ruang |
| Titik dari peta: kolom menampilkan "Memuat lokasi…" sampai nama tempat tiba, koordinat hanya bila nama tidak ditemukan | Koordinat tidak bermakna bagi pengguna |
| Klik di kolom (atau setelah menghapusnya) langsung mengaktifkan pilih-di-peta untuk kolom itu | Tidak perlu menekan tombol pin dulu; pindah ke kontrol lain atau Escape membatalkan |
| Kepala panel "SIPPolusi / Jakarta"; ikon jalan kaki dan sepeda lebih tegas | Nama aplikasi sebagai identitas; ikon terbaca sekilas |
| Desktop: panel bersudut bulat di kanan dan bisa disembunyikan lewat tab di tepinya; ponsel: lembar bawah bisa ditarik buka-tutup lewat pegangan atau kepalanya, kredit ikut tersembunyi saat tertutup | Peta bisa dilihat penuh bila diperlukan |

**Berkas.** [`main.ts`](../../src/frontend/src/main.ts), [`results-view.ts`](../../src/frontend/src/results-view.ts),
[`place-search.ts`](../../src/frontend/src/place-search.ts) (`PointNamer` kini juga melaporkan bila nama tidak ditemukan).

### 10.2 Peta

| Perubahan | Alasan |
|---|---|
| Peta dasar vektor OpenFreeMap "liberty" (data OpenStreetMap, gratis, tanpa kunci API) menggantikan ubin raster `tile.openstreetmap.org`; `VITE_BASEMAP_STYLE` untuk gaya lain, `VITE_BASEMAP_TILES` tetap bisa memakai ubin raster | Ikon tempat dan label tajam di setiap zoom; kebijakan penggunaan ubin OSM tidak mengizinkan pemakaian berat oleh aplikasi |
| Landmark terkenal tampil sejak zoom 11 dari [`landmarks.json`](../../src/frontend/src/landmarks.json): 102 tempat OSM di wilayah studi yang punya tautan Wikidata, 26 di antaranya utama (Monas, Istiqlal, GBK, …) dengan urutan prioritas. Diperbarui dengan [`scripts/build_frontend_landmarks.py`](../../scripts/build_frontend_landmarks.py) | Ubin vektor baru memuat tempat sejak zoom 14 (selain stasiun); peta kota tanpa landmark sulit dikenali |
| Heatmap dan rute digambar di atas jalan layang dan gedung, di bawah label | Sebelumnya flyover dan gedung 3D menutupi rute sehingga rute tampak terputus |
| Palet antarmuka diambil dari peta dasar: latar, permukaan, dan garis dari warna latar dan tepi jalan peta; aksen hijau taman yang digelapkan (kontras ≥ 4,5:1, teks putih di tombol 6,1:1); panel samping putih | Panel dan peta tampak satu permukaan |
| Kredit peta pindah dari pojok peta ke kaki panel | Peta bersih; kredit tetap dekat peta |
| Lokasi pengguna selalu tampil (dipantau sejak halaman dibuka); tombol lokasi hanya memusatkan peta, tidak mengisi titik asal | Seperti aplikasi peta; mengisi asal tetap lewat "Gunakan lokasi saya sebagai asal" |
| Dihapus: kartu ruas saat heatmap diklik, kotak legenda rute | Tidak dibutuhkan untuk memilih rute |
| Tombol peta (heatmap, lokasi, zoom) satu tumpukan, rata kanan 12 px dengan legenda | Rapi dan tidak saling menimpa di ponsel |

**Berkas.** [`map-view.ts`](../../src/frontend/src/map-view.ts), [`config.ts`](../../src/frontend/src/config.ts),
[`style.css`](../../src/frontend/src/style.css).

### 10.3 Legenda dan "Tentang indeks"

| Perubahan | Alasan |
|---|---|
| Lapisan PM2.5 dan NO2 memberi angka skala dalam µg/m³ (PM2.5: 0 · 7,5 · 15 · 30 · 45; NO2: 0 · 12,5 · 25 · 50 · 75); Gabungan tetap 0–3 | Warna tetap kelipatan pedoman WHO, tetapi angkanya kini konsentrasi yang bisa dibaca |
| Dihapus dari legenda: catatan "1,0 = pedoman WHO", kunci "Tanpa estimasi / Keyakinan rendah", jam data | Legenda menjadi skala dan pemilih lapisan saja |
| Di ponsel tombol lipat legenda berlabel "Kualitas udara" dan judul di dalamnya disembunyikan | Satu judul, bukan dua |
| "Tentang indeks" menjadi popup ([`index-info.ts`](../../src/frontend/src/index-info.ts)): arti setiap warna dengan saran singkat, PM2.5 dan NO2 dalam bahasa sehari-hari, cara Gabungan dihitung (grafik contoh 2× + 1× → 1,5× dan rumus (PM2.5/15 + NO2/25)/2), serta sumber data (pedoman WHO 2021, Sentinel-5P, GEOS-CF, Landsat, VIIRS, Open-Meteo, OSM) | Penjelasan cukup panjang untuk sebuah popup; nama kelas, warna, dan angka WHO diambil dari konstanta yang sama dengan peta |

### 10.4 Navigasi

| Perubahan | Alasan |
|---|---|
| Tata letak seperti Google Maps: spanduk instruksi hijau di atas (dengan "Lalu …" bila belokan berikutnya dekat), kartu bawah berisi sisa waktu, jarak · jam tiba, dan tombol **Keluar** merah; status (sinyal lemah, keluar rute) sebagai pil kecil | Pola yang sudah dikenal pengguna navigasi |
| Kamera dimiringkan 55°, peta diputar searah perjalanan, pengguna di bagian bawah; setelah navigasi peta kembali datar menghadap utara | Jalan di depan lebih terlihat (rincian di [TI-SE-13](../ti-se-13/README.md)) |
| Rute yang sudah dilewati abu-abu, sisanya hijau lebih tebal; panah arah pada penanda putih | Kemajuan terlihat sekilas |
| Heatmap disembunyikan selama navigasi dan kembali bila sebelumnya menyala | Peta lebih bersih saat bergerak |
| Desktop: panel tetap tampil (hanya baca) di samping peta; ponsel: peta penuh | Desktop punya ruang untuk keduanya |
| Dihapus: catatan privasi posisi, pil "Anda telah tiba" (spanduk sudah menyatakannya) | Lihat tabel di bawah untuk catatan privasi |

**Berkas.** [`nav-view.ts`](../../src/frontend/src/nav-view.ts), [`navigation.ts`](../../src/frontend/src/navigation.ts),
[`nav-geometry.ts`](../../src/frontend/src/nav-geometry.ts), [`map-view.ts`](../../src/frontend/src/map-view.ts).

### 10.5 Interaksi

| Perubahan | Alasan |
|---|---|
| Tooltip bergaya aplikasi menggantikan tooltip bawaan peramban ([`tooltip.ts`](../../src/frontend/src/tooltip.ts)); tombol peta di tepi kanan menampilkannya ke kiri | Konsisten dengan tampilan aplikasi |
| Transisi halus: tombol (warna dan efek tekan), lembar bawah, popup, heatmap memudar, daftar saran, baris rute, spanduk dan kartu navigasi. Satu skala durasi (0,15 / 0,22 / 0,32 s); pengguna dengan "kurangi gerakan" mendapat perubahan instan | Perubahan keadaan lebih mudah diikuti |

### 10.6 Tangkapan layar

Stack lokal lengkap, rute sepeda Monas → Bundaran HI (titik dipilih lewat klik peta), Chrome headless.

| | |
|---|---|
| ![Hasil rute dengan heatmap](01-hasil-rute.jpg) | ![Popup Tentang indeks](02-tentang-indeks.jpg) |
| **01** Hasil rute di bawah isian, heatmap Gabungan, landmark, legenda | **02** Popup "Tentang indeks" |
| ![Navigasi desktop](03-navigasi-desktop.jpg) | ![Ponsel: hasil](04-ponsel-hasil.jpg) ![Ponsel: navigasi](05-ponsel-navigasi.jpg) |
| **03** Navigasi desktop: kamera miring, spanduk "Lalu", kartu Keluar, panel hanya baca | **04–05** Ponsel 390 px: lembar bawah, dan navigasi layar penuh |

## 11. Putaran ketiga

Berdasarkan tinjauan berikutnya pada aplikasi yang berjalan.

| Perubahan | Alasan |
|---|---|
| Kotak selisih paparan berlatar putih. Angka dan teksnya hijau tombol bila rute **mengurangi** paparan (mis. −7,3%), abu-abu bila **menambah** paparan (+5,0%) atau tidak bisa dibandingkan | Warna hijau hanya untuk kabar baik, sama dengan tombol aksi; latar berwarna sebelumnya bersaing dengan daftar rute |
| Jarak tombol **Cari rute** ke kotak di bawahnya dirapatkan (±34 px → 16 px) | Hasil terasa menyambung dengan tombol yang baru ditekan |
| Baris rute menampilkan keyakinan di samping paparan: "Paparan 110,7 · Keyakinan 0,27 (rendah)" (*diganti, lihat 13: kini kategori saja, "Keyakinan rendah"*) | Transparansi (trustworthy AI): angka paparan adalah estimasi model, dan pengguna perlu tahu seberapa yakin modelnya. Kategori mengikuti ambang yang sama dengan peta (rendah < 0,4 ≤ sedang < 0,7 ≤ tinggi) |
| Heatmap: selama data suatu area dimuat, area itu menampilkan sel abu-abu yang berdenyut pelan (skeleton); sel yang sudah ada tetap tampil di atasnya, dan pemuatan pertama memudar masuk | Pemuatan tidak lagi tampak kaku (kotak sel yang tiba-tiba muncul); pengguna melihat bahwa data sedang datang. Tanpa denyut bila pengguna memilih "kurangi gerakan" |
| Selama navigasi, isian pencarian rute diabu-abukan dan dikunci, dengan catatan "Akhiri navigasi untuk mencari rute lain."; klik peta tidak lagi bisa memindahkan titik | Mencari rute lain di tengah navigasi akan mengganti rute yang sedang diikuti; pengguna harus keluar dulu |
| Tombol sembunyikan panel pindah ke dalam kepala panel (ikon sidebar), seperti sidebar pada antarmuka chat (Claude, ChatGPT); saat panel tersembunyi, tombol yang sama tampil sebagai kartu di kiri atas peta (*diganti, lihat 13: kembali menjadi tab bertanda panah di tepi panel*) | Pola yang sudah dikenal; tab di tepi panel sebelumnya mudah terlewat dan menutupi peta |
| Status "Memperbarui…" pada legenda diganti cakram pemuatan kecil di samping judul "Kualitas udara" (juga pada tombol legenda di ponsel); teksnya tetap dibacakan pembaca layar | Baris status yang muncul-hilang menggeser isi legenda setiap kali peta digeser |
| Di luar wilayah studi peta diabu-abukan penuh (tanpa jalan dan label) dengan tepi putus-putus (*diganti, lihat 13: kini mengikuti batas administratif Jakarta*) | Menunjukkan sejak awal di mana rute bisa dicari. Batasnya persegi wilayah studi yang sama dengan Backend, Data Worker, dan pemeriksaan isian (106,68–106,98 BT, 6,08–6,38 LS); repositori tidak memuat poligon batas administratif Jakarta |
| Saran tempat di luar wilayah studi tampil abu-abu dengan keterangan "Di luar Jakarta" dan tidak bisa dipilih (klik, Enter, dan panah melewatinya). Titik di luar wilayah yang tetap masuk (mis. klik peta) langsung memunculkan galat pada kolomnya | Pengguna tahu mengapa tempat itu tidak bisa dipakai, tanpa menunggu pencarian rute gagal. Backend saat ini sudah menyaring hasil di luar wilayah, jadi saran abu-abu adalah pengaman tambahan |
| Nama aplikasi ditulis **SIPPolusi** di semua tempat | Ejaan resmi nama proyek |

**Berkas.** [`results-view.ts`](../../src/frontend/src/results-view.ts) (`confidenceText`),
[`map-view.ts`](../../src/frontend/src/map-view.ts) (`showHeatSkeleton`, `skeletonCells`, `addOutsideMask`),
[`place-combobox.ts`](../../src/frontend/src/place-combobox.ts) (`placeInStudyArea`),
[`legend.ts`](../../src/frontend/src/legend.ts), [`main.ts`](../../src/frontend/src/main.ts),
[`style.css`](../../src/frontend/src/style.css), [`index.html`](../../src/frontend/index.html).
Tes baru: [`place-combobox.test.ts`](../../src/frontend/src/place-combobox.test.ts).

## 12. Logo, animasi, dan keluar rute

| Perubahan | Alasan |
|---|---|
| Logo baru di [`public/`](../../src/frontend/public/) (PNG transparen 512/192 px, favicon 64 px, karya asli `logo-source.jpg`; dibuat ulang dengan [`scripts/build_frontend_logo.py`](../../scripts/build_frontend_logo.py)); dipakai di kepala panel, ikon tab, dan ikon layar utama ponsel | Identitas aplikasi yang konsisten |
| Layar pembuka: logo tumbuh masuk lalu melayang pelan, nama dan tagline naik, bilah tipis berjalan; hilang setelah peta siap (paling cepat 1,4 s, paling lama 6 s) | Halaman tidak tampak kosong saat peta dan gaya vektornya dimuat |
| Arahkan kursor ke pil moda: pejalan mengayun lengan dan kaki, roda sepeda berputar; ke tombol pilih di peta: pin melompat dan mendarat | Umpan balik kecil yang membuat kontrol terasa hidup |
| Slider prioritas: lingkar halo pada pegangan saat diarahkan atau ditahan, label zona yang aktif menebal, pegangan "meletup" saat berpindah zona | Posisi slider lebih mudah dibaca tanpa angka α/β |
| Setelah rute tampil, memindahkan titik asal atau tujuan (seret pin, klik peta, pilih tempat, lokasi saya) menghapus rute lama | Rute yang digambar di antara titik yang sudah berubah menyesatkan |
| Saat keluar rute, spanduk navigasi berubah kuning: "Kembali ke rute · ±80 m dari rute" sampai pengguna kembali atau rute baru tiba | Belokan berikutnya dari rute yang sudah ditinggalkan menyesatkan |
| Panel uji keluar rute (bawaan hanya pada `npm run dev`; diatur `VITE_NAV_TEST_PANEL`), lihat [Alat bantu pengembangan](#alat-bantu-pengembangan) | Kasus keluar rute bisa diuji kapan saja tanpa berjalan sungguhan |
| Penanda posisi: lingkaran biru dengan figur putih pejalan kaki atau pesepeda sesuai moda yang dipilih (selama navigasi: moda rute yang dinavigasikan). Hanya baji arah yang berputar mengikuti arah gerak; figurnya tetap tegak walau peta diputar | Pengguna melihat moda perjalanannya di peta; sebelumnya seluruh penanda ikut berputar sehingga figur akan terbalik |

Semua animasi berhenti bagi pengguna yang memilih "kurangi gerakan".

**Berkas.** [`public/`](../../src/frontend/public/), [`index.html`](../../src/frontend/index.html),
[`dom.ts`](../../src/frontend/src/dom.ts) (ikon pejalan dan sepeda dipecah menjadi bagian yang bisa digerakkan),
[`map-view.ts`](../../src/frontend/src/map-view.ts) (`setUserMode`), [`nav-view.ts`](../../src/frontend/src/nav-view.ts)
(`offRouteStep`), [`position-sim.ts`](../../src/frontend/src/position-sim.ts) (`setDetour`, `simPanel`),
[`main.ts`](../../src/frontend/src/main.ts), [`style.css`](../../src/frontend/src/style.css).
Tes baru: [`position-sim.test.ts`](../../src/frontend/src/position-sim.test.ts).

## 13. Perubahan dari tinjauan tim (commit `c0583bb`)

Ditambahkan oleh peninjau sesudah putaran ketiga; dicatat di sini agar dokumen sesuai dengan kode.

| Perubahan | Alasan |
|---|---|
| Area di luar Jakarta kini mengikuti **batas administratif Jakarta** (*diganti, lihat 16: mask kembali ke persegi wilayah layanan, batas Jakarta tinggal garis putus-putus*) ([`jakarta-boundary.json`](../../src/frontend/src/jakarta-boundary.json), MultiPolygon), bukan persegi wilayah studi. Di luar batas hanya bentuk peta (laut, danau, sungai) yang tetap tergambar; jalan layang, label, dan ikon tempat dibatasi di dalam Jakarta | Peta menunjukkan Jakarta yang sebenarnya, bukan potongan Tangerang, Depok, dan Bekasi yang ikut masuk persegi. Catatan: Backend dan pemeriksaan isian tetap memakai persegi wilayah studi, jadi titik di antara batas dan persegi masih diterima |
| Arsiran keyakinan rendah pada heatmap dihapus | Peta lebih bersih; keyakinan kini ditampilkan per rute di daftar |
| Baris rute: "Paparan 110,7 indeks·menit · Keyakinan rendah" (kategori saja, tanpa angka; satuan kembali ditampilkan) (*keyakinan dipindah ke baris sendiri, lihat 15*) | Kategori lebih mudah dipahami daripada angka 0–1 |
| Masalah sinyal GPS tampil sebagai peringatan di tengah peta yang diredupkan (ikon kerucut lalu lintas, tombol **Keluar**), bukan pil kecil; teks "Mencoba lagi…" | Masalah GPS menghentikan navigasi secara praktis, jadi harus terlihat jelas |
| Tombol sembunyikan panel kembali menjadi tab kecil di tepi panel dengan panah | Pola aplikasi peta |
| Judul popup indeks menjadi "Tentang indeks" | Sama dengan tautan yang membukanya |

## 14. Tanggapan atas review PR #119

Review [PR #119](https://github.com/ppthimmel/SIPPolusi/pull/119) (RunningPie, *changes requested*). Setiap temuan
diperbaiki dan diperiksa di peramban terhadap stack lokal lengkap.

| Temuan | Perbaikan | Diperiksa |
|---|---|---|
| **P1.** Saat pencarian baru berjalan, rute lama masih bisa dicapai dengan Tab dan Enter, lalu navigasi dimulai pada perjalanan yang akan diganti | Hasil lama dibuat `inert` (tidak bisa dicapai papan ketik maupun pointer) selama pencarian; `startNavigation` menolak dimulai bila `state.busy` | Selama pencarian ulang `#result-view` inert dan tombol **Mulai navigasi** tidak bisa menerima fokus; sesudahnya bisa lagi |
| **P1.** Saat keluar dari navigasi, permintaan heatmap bisa memakai batas kamera yang masih mengikuti posisi GPS terakhir | Sesudah navigasi, `heatArea()` tetap memakai area rute (`nav.exitLine`) sampai pengguna menggeser peta dengan tangan atau mencari rute baru | Kamera selama navigasi: sekitar Monas saja (posisi GPS). Dua permintaan `/v1/exposure-surface` sesudah keluar: bbox seluruh rute (Monas → tujuan, dengan margin), bukan bbox kamera |
| **P2.** Respons pencarian untuk isian yang sudah berubah tetap ditampilkan; label tempat diambil dari isian saat respons tiba | Pencarian yang tertunda dibatalkan diam-diam bila perjalanan berubah: titik berpindah (`setPoint`), mengetik (`onTyped`), tukar asal-tujuan, ganti moda, atau ganti prioritas. Label tempat diambil saat permintaan dikirim | Kirim pencarian lalu langsung hapus tujuan: status sibuk hilang seketika, respons yang datang kemudian diabaikan (tidak ada rute di panel maupun peta, tanpa pesan "dibatalkan") |
| **P2.** Bila gaya peta dasar gagal dimuat, sumber rute dan heatmap tidak pernah dibuat | Gaya cadangan minimal yang dibundel (`FALLBACK_STYLE`: latar polos); dipakai bila gaya gagal dimuat atau belum tiba dalam 15 detik, lalu semua lapisan aplikasi dibuat di atasnya | Dengan permintaan ke OpenFreeMap diblokir, peta beralih ke gaya cadangan dan sumber heatmap, rute, serta mask siap dalam 0,25 detik |
| **P2.** Penjelasan pemulihan navigasi (mengapa rute baru gagal, kapan dicoba lagi) hanya ada di atribut `title`, tidak bisa dibuka di layar sentuh atau papan ketik | Penjelasan ditampilkan langsung sebagai baris kedua pada pil status | Pil menampilkan "Anda keluar dari rute · Mencari rute baru dari posisi Anda…"; tanpa atribut `title` |
| Atribusi peta harus tetap terlihat saat panel disembunyikan | Baris kredit kecil di peta ("OpenFreeMap · © OpenMapTiles · © kontributor OpenStreetMap") saat panel desktop disembunyikan, lembar bawah ponsel tertutup, atau navigasi di ponsel | Tersembunyi saat panel terbuka (kredit ada di kaki panel), tampil saat panel disembunyikan |
| Konfirmasi keputusan PNF-07 dan PNF-06 / RI-09 | **Belum diputuskan.** Lihat tabel di bawah; perlu keputusan pemilik produk | — |

**Berkas.** [`main.ts`](../../src/frontend/src/main.ts) (`cancelPendingSearch`, `heatArea`, `submit`, `startNavigation`,
`renderCredits`), [`map-view.ts`](../../src/frontend/src/map-view.ts) (`FALLBACK_STYLE`),
[`nav-view.ts`](../../src/frontend/src/nav-view.ts), [`index.html`](../../src/frontend/index.html),
[`style.css`](../../src/frontend/src/style.css).

## 15. Satuan, penjelasan paparan, dan status pemuatan heatmap

| Perubahan | Alasan |
|---|---|
| Satuan paparan diperiksa: `indeks·menit` benar. Backend menjumlahkan indeks tiap ruas × menit di ruas itu (Σ Iₑ τₑ); indeks = rata-rata PM2.5/15 dan NO2/25 (pedoman WHO), sehingga tak bersatuan, dan satuannya menjadi indeks × menit. Untuk respons lama berlabel `pm25_ug_m3_min`, satuan tetap µg/m³·menit | Angka tanpa satuan yang benar menyesatkan |
| Keyakinan ("Keyakinan rendah/sedang/tinggi") pindah ke baris sendiri di bawah paparan; titik pemisah "·" di depannya dihapus | Dua informasi berbeda tidak lagi berdempet dalam satu baris; baris paparan tidak terpotong di ponsel |
| Legenda heatmap: satuan di atas skala, rata kanan, "indeks" untuk Gabungan dan "µg/m³" untuk PM2.5 dan NO2; ikut berganti saat lapisan diganti | Angka 0,5 / 1 / 2 / 3 (atau 7,5 / 15 / …) tanpa satuan tidak jelas apakah indeks atau konsentrasi |
| Tombol **ⓘ** di samping angka paparan. Isinya singkat: "Indeks: rata-rata PM2.5 dan NO2." (*diganti, lihat 16: menyebut pembagian dengan pedoman WHO*) dan "Paparan = indeks × menit, dijumlah sepanjang rute.", ditambah tautan **Selengkapnya** ke popup "Tentang indeks" | Pengguna bisa tahu arti angka tanpa meninggalkan daftar rute; rincian rumus tetap ada di popup. Teks dibuat sependek mungkin atas permintaan |
| ⓘ berupa *toggletip*: muncul saat diarahkan kursor atau difokus, klik/ketuk menahannya terbuka sampai klik di luar, klik lagi, atau Escape. Teksnya ada di halaman (bukan atribut `title`), tombolnya 24 × 24 px dengan `aria-expanded` dan `aria-controls` | Bisa dibuka dengan mouse, sentuh, dan papan ketik, dan terbaca pembaca layar (temuan serupa pada review PR #119 tentang `title`). Target 24 px memenuhi WCAG 2.5.8 |
| Paparan dan keyakinan dikeluarkan dari tombol pilih rute ke baris di bawahnya (`.route-details`); klik pada baris itu tetap memilih rute, kecuali klik pada ⓘ atau gelembungnya | Tombol ⓘ tidak boleh berada di dalam tombol lain (HTML tidak mengizinkan elemen interaktif bersarang) |
| Jarak antara baris "via …" dan baris paparan dirapatkan menjadi sekitar 4 px | Kolom waktu yang dua baris sebelumnya mendorong baris paparan turun (celah 21 px); kini kolom waktu tidak lagi menambah tinggi dan baris paparan diberi ruang kanan agar tidak menabrak waktu dan jarak |
| Saat tombol heatmap ditekan, peta diredupkan dengan lapisan hitam transparan (28%) dan pil di tengah berisi spinner serta "Memuat heatmap…", sampai data tiba atau gagal; mematikan heatmap juga menghilangkannya | Umpan balik langsung atas tekanan tombol: tanpa ini, beberapa ratus milidetik pertama tampak seperti tidak terjadi apa-apa |
| Lapisan itu hanya untuk tekanan tombol; pembaruan saat peta digeser tetap memakai skeleton sel abu-abu (11). Lapisan berada di bawah tombol peta dan legenda, tidak menangkap klik (peta tetap bisa digeser dan di-zoom), muncul-hilang dengan transisi pudar, dan disembunyikan dari pembaca layar (status legenda sudah mengumumkan "Memuat heatmap…") | Meredupkan seluruh peta setiap kali digeser akan mengganggu; pengguna tidak boleh terkunci menunggu |

**Berkas.** [`results-view.ts`](../../src/frontend/src/results-view.ts) (`exposureTip`, `.route-details`),
[`legend.ts`](../../src/frontend/src/legend.ts) (`.scale-unit`), [`main.ts`](../../src/frontend/src/main.ts)
(`showHeatVeil`), [`index.html`](../../src/frontend/index.html) (`#map-loading`),
[`style.css`](../../src/frontend/src/style.css).

**Diperiksa.** Di peramban terhadap stack lokal: ⓘ terbuka saat hover, fokus, dan klik, tertutup dengan klik di
luar dan Escape; celah di bawah "via" 4 px tanpa tumpang tindih; lapisan pemuatan tampil 1 ms setelah tombol
ditekan dan hilang saat data tiba (~370 ms), tidak tampil saat peta digeser, hilang saat heatmap dimatikan.
`npm test` (204 tes) dan `npm run build` lulus.

## 16. Tanggapan atas review kedua PR #119

Review kedua [PR #119](https://github.com/ppthimmel/SIPPolusi/pull/119#pullrequestreview-6096810762) (RunningPie,
*changes requested*, pada `0c6ef24`).

| Temuan | Perbaikan |
|---|---|
| **P2.** Setelah tukar asal-tujuan atau mengetik ulang isian, hasil rute lama tetap ada: **Mulai navigasi** menavigasi ke tujuan lama padahal isian sudah berbalik | Tukar asal-tujuan dan `onTyped` kini juga membuang hasil yang sudah selesai (`dropResult`), sama seperti `setPoint`; tidak berlaku selama navigasi berjalan |
| **P2.** Mask batas administratif menyembunyikan heatmap, padahal rute dan pemeriksaan isian menerima persegi wilayah studi yang lebih besar (mis. −6,20; 106,72 diterima tetapi di luar poligon), jadi rute bisa melewati area yang datanya disembunyikan | Mask abu-abu, filter garis jalan heatmap, label, dan ikon tempat kini memakai persegi wilayah layanan (`STUDY_AREA`), sama dengan Backend dan pemeriksaan isian. Batas administratif Jakarta digambar terpisah sebagai garis putus-putus (sumber `jakarta-border`), hanya untuk orientasi |
| **P2.** Teks ⓘ terbaca seperti rata-rata langsung konsentrasi PM2.5 dan NO₂ | "Indeks: rata-rata PM2.5 dan NO₂ setelah masing-masing dibagi ambang pedoman WHO-nya." / "The index averages PM2.5 and NO₂ after dividing each by its WHO guideline." |
| Konfirmasi PNF-07 dan PNF-06 / RI-09 untuk build evaluasi UX | Ketiganya berlaku dan dikembalikan ke layar sebagai teks kecil (`.fine-print`), dengan teks Indonesia di bawah dan terjemahan Inggrisnya: |

| Kebutuhan | Teks | Letak |
|---|---|---|
| PNF-07 · disclaimer paparan | "Paparan polusi adalah estimasi model dan dapat berbeda dari kondisi sebenarnya. Gunakan sebagai pertimbangan memilih rute. Ini bukan saran medis." | Di bawah tombol **Cari rute**; saat rute tampil, pindah ke bawah daftar rute (*diganti, lihat 17: baris pendek dengan ⓘ di bawah kotak selisih*) |
| PNF-06 · pencarian tempat | "Teks pencarian dan koordinat titik yang Anda pilih dapat dikirim ke layanan pencarian lokasi untuk menampilkan nama atau saran tempat." | Di bawah isian asal dan tujuan (*diganti, lihat 17: pop-up persetujuan*) |
| PNF-06 / RI-09 · navigasi | "Posisi GPS Anda diproses di perangkat selama navigasi. Jika rute perlu dihitung ulang, posisi saat itu dikirim ke SIPPolusi sebagai titik awal rute baru." | Di bawah daftar rute, sekali untuk semua tombol **Mulai navigasi** (*diganti, lihat 17: pop-up persetujuan*) |

Di luar review: di ponsel, tombol lokasi saya dan "Gunakan lokasi saya sebagai asal" memusatkan titik pada
seluruh peta, sehingga tertutup lembar bawah yang terbuka. `MapView.flyTo` kini menerima tinggi yang ditutup
lembar bawah (`panelInset()`) dan menggeser titik ke tengah bagian peta yang terlihat, memakai `offset` (bukan
padding kamera) agar tidak ada sisa pada kamera (`0c6ef24`).

**Berkas.** [`main.ts`](../../src/frontend/src/main.ts) (`onTyped`, tombol tukar),
[`map-view.ts`](../../src/frontend/src/map-view.ts) (`addOutsideMask`, `flyTo`),
[`results-view.ts`](../../src/frontend/src/results-view.ts) (`exposureTip`, `renderResult`),
[`index.html`](../../src/frontend/index.html), [`style.css`](../../src/frontend/src/style.css) (`.fine-print`).

**Diperiksa.** `tsc --noEmit` bersih, `npm test` (204 tes) dan `npm run build` lulus. Belum diperiksa di peramban.

## 17. Tanggapan atas review ketiga PR #119

Review [izin lokasi](https://github.com/ppthimmel/SIPPolusi/pull/119#pullrequestreview-6097139214) dan
[letak catatan](https://github.com/ppthimmel/SIPPolusi/pull/119#pullrequestreview-6097141905) (RunningPie, pada `fefd8b2`).
Catatan dari bagian 16 diganti dengan rancangan di bawah, atas keputusan pemilik produk.

| Temuan | Perbaikan |
|---|---|
| Pemantauan lokasi dimulai saat halaman dibuka, jadi pengunjung pertama bisa melihat permintaan izin lokasi dari browser sebelum memilih fitur lokasi atau membaca kegunaannya | Pemantauan saat halaman dibuka hanya berjalan bila izin lokasi sudah diberikan sebelumnya (Permissions API) atau lokasi palsu pengembangan (`?lokasi=`) aktif; selain itu menunggu fitur lokasi. Selesai navigasi, pemantauan dilanjutkan dengan aturan yang sama |
| Beri konteks sebelum browser meminta izin GPS; **P2.** catatan privasi navigasi berada di bawah tombol **Mulai navigasi** | Satu pop-up persetujuan "Privasi data lokasi" berisi catatan pencarian tempat (PNF-06) dan catatan navigasi (PNF-06 / RI-09), dengan tombol **Tidak setuju** / **Setuju**. Muncul sebelum hal pertama yang mengirim atau membaca lokasi: fokus ke isian asal atau tujuan (mengetik langsung mencari tempat), klik peta atau tombol pilih di peta, "Gunakan lokasi saya sebagai asal", tombol lokasi saya, dan **Mulai navigasi**. Jadi persetujuan selalu mendahului permintaan izin lokasi dari browser dan tombol navigasi. **Tidak setuju** (atau Escape): tidak ada yang dikirim atau diisi, pesan singkat menjelaskan bahwa titik hanya bisa dipilih setelah setuju (pesan itu hilang begitu pengguna setuju), dan percobaan berikutnya membuka pop-up lagi. Tombol **Tidak setuju** memakai merah pesan galat di atas latar putih. **Setuju** diingat di browser ini (`localStorage`, kunci `sippolusi.privacy-consent.v1`, hanya penanda, bukan posisi); bila penyimpanan diblokir, berlaku untuk halaman itu saja. Tautan **Privasi** di kaki panel membuka teks yang sama untuk dibaca lagi ([`consent.ts`](../../src/frontend/src/consent.ts)) |
| **P2.** Disclaimer ada di dalam panel yang bergulir dan bisa tidak terlihat | Disclaimer dipindah ke hasil rute, tepat di bawah kotak selisih paparan ("−11,0% paparan polutan dibanding rute tercepat …") yang ia jelaskan: baris pendek yang selalu terlihat "Estimasi model, bukan saran medis" dengan tombol **ⓘ** berisi teks PNF-07 lengkap. Pada rute yang identik (tanpa kotak selisih) baris yang sama tampil di atas daftar rute. Salinan di bawah tombol **Cari rute**, di kaki panel, di baris kredit peta, dan di kartu navigasi dihapus |
| (Dari pemilik produk) Gelembung ⓘ paparan tertutup baris rute berikutnya, sehingga **Selengkapnya** tidak bisa diklik | Setiap baris rute menyimpan transformasi dari animasi masuknya, sehingga menjadi lapisan tersendiri dan baris sesudahnya tergambar di atas gelembung baris sebelumnya. Baris yang gelembungnya terbuka kini dinaikkan (`.route-row:has(.info-pop:not([hidden])) { z-index: 2 }`) |

Semua teks catatan satu sumber di [`notices.ts`](../../src/frontend/src/notices.ts). Tombol ⓘ paparan dan ⓘ disclaimer
memakai komponen yang sama (`toggletip` di `results-view.ts`).

**Berkas.** [`consent.ts`](../../src/frontend/src/consent.ts) (baru, dengan tes), [`notices.ts`](../../src/frontend/src/notices.ts)
(baru), [`main.ts`](../../src/frontend/src/main.ts) (`withConsent`, `resumeShowingLocation`, `showMyLocation`,
`useMyLocation`, `startNavigation`, `renderCredits`), [`results-view.ts`](../../src/frontend/src/results-view.ts)
(`estimateNote`, `toggletip`), [`index.html`](../../src/frontend/index.html), [`style.css`](../../src/frontend/src/style.css).

**Diperiksa.** `tsc --noEmit` bersih, `npm test` (209 tes, 5 baru di `consent.test.ts`) dan `npm run build` lulus.
Belum diperiksa di peramban.

**Review berikutnya** ([6097216741](https://github.com/ppthimmel/SIPPolusi/pull/119#pullrequestreview-6097216741), pada `0b55257`):
letak disclaimer dinyatakan sudah dapat diterima. Satu temuan diperbaiki:

| Temuan | Perbaikan |
|---|---|
| **P2.** Bila izin lokasi browser sudah diberikan sebelumnya tetapi pemberitahuan privasi belum disetujui (instalasi lama yang diperbarui, atau penyimpanan persetujuan dihapus), pemantauan GPS tetap dimulai saat halaman dibuka tanpa pemberitahuan | `resumeShowingLocation` kini juga mensyaratkan `hasConsent()`; tanpa persetujuan, pemantauan menunggu fitur lokasi, yang meminta persetujuan lebih dulu. Lokasi palsu pengembangan (`?lokasi=`) tetap langsung jalan karena bukan GPS sungguhan |

## 18. Tiga pilihan rute, weighted A*, dan batas Jakarta

Branch `frontend-enhancement-2` (dari `dev`). Bagian ini **mengganti** slider prioritas (2, 10.1, 12) dan mask persegi
dari bagian 16.

| Perubahan | Alasan |
|---|---|
| Slider **Prioritas perjalanan** dihapus. Setiap pencarian menghasilkan hingga tiga rute, berurutan: **Paling bersih** (α = 0), **Seimbang** (α = 0,5), **Paling cepat** (α = 1), dengan β = 1 − α. Rute pertama terpilih; setiap baris punya tombol **Mulai navigasi** sendiri | Pengguna tidak perlu menebak bobot sebelum mencari; ia membandingkan hasilnya langsung dan memilih |
| Dua permintaan `POST /v1/routes` dikirim bersamaan (α = 0 dan α = 0,5). Rute α = 1 diambil dari rute pembanding (`comparison`) yang selalu ada di respons | Pada α = 1 fungsi tujuan weighted A* hanya waktu tempuh, jadi optimumnya adalah rute tercepat yang sudah dihitung Backend (PF-09). Satu pencarian = dua permintaan, di bawah *burst* 5 per alamat IP di gateway (Tabel 3.15). Kontrak API tidak berubah |
| Rute yang sama (garis identik) hanya tampil sekali. Bila rute seimbang sama dengan rute lain, namanya tidak disebut ("Paling bersih", "Paling cepat"); bila rute paling bersih sama dengan rute paling cepat: "Paling bersih · Paling cepat" | Tidak ada baris kembar di daftar maupun garis bertumpuk di peta; "Seimbang" hanya berarti bila ia rute tersendiri |
| Bila satu permintaan gagal, atau Backend jatuh ke rute tercepat (`route_source: baseline` / `preference_applied: false`), pilihan itu dihilangkan dan catatan "Sebagian pilihan rute tidak tersedia" muncul. Bila keduanya gagal, galat ditampilkan seperti sebelumnya | Daftar tidak menampilkan rute tercepat dengan label "Paling bersih" |
| Kotak selisih besar ("−11,0% paparan …") diganti satu baris per rute: "Paparan 242,1 indeks·menit ▼ 0,3% ⓘ" (▼ hijau: paparan lebih rendah dari rute paling cepat; ▲ abu-abu: lebih tinggi; "± 0%": setara). Artinya dalam kata-kata ada untuk pembaca layar dan sebagai *tooltip*. Selisih waktu tidak ditulis (kedua waktu sudah tampil di kanan). Di panel yang terlalu sempit baris itu patah sekali, sebelum ▼/▲, dan ⓘ ikut ke baris kedua | Dengan tiga rute, selisih tiap rute terhadap rute paling cepat lebih jelas di barisnya sendiri |
| Nama pilihan ("Paling bersih", "Seimbang", "Paling cepat") pindah ke atas "via …"; ukurannya tetap (nama kecil abu-abu, "via …" besar). Tinggi baris via disiapkan sejak awal, jadi baris tidak bergeser saat nama jalan tiba. Efek *hover* abu-abu pada baris rute dihapus | Pilihan rute terbaca lebih dulu, nama jalan tetap menonjol |
| Rute paling bersih diberi tanda hati berisi daun (ikon `clean` di [`dom.ts`](../../src/frontend/src/dom.ts)) di kanan "Paling bersih", berwarna hijau palet (`--green`) | Pilihan paling sehat mudah dikenali sekilas |
| Catatan "Estimasi terakhir pukul 15.00 WIB. Kondisi sekarang bisa berbeda." dihapus dari hasil rute. Waktu data tetap ada di **Sumber data dan versi**, dan legenda tetap menandai data lama | Mengurangi teks di atas daftar rute |
| Heatmap dimatikan saat rute ditemukan (dulu dinyalakan otomatis); tombol heatmap tetap bisa menyalakannya lagi | Garis rute lebih mudah dibaca di peta polos |
| Peta: rute terpilih hijau penuh, pilihan lain abu-abu putus-putus; memilih baris memindahkan garis hijau | Bentuk garis, bukan warna saja, membedakan rute (PNF-08) |
| Rute ulang saat navigasi meminta α pilihan yang sedang dinavigasi (Paling cepat: rute pembanding respons). Baris gabungan dinavigasi sebagai pilihan yang menjadi namanya: bila rute seimbang = rute paling cepat, baris "Paling cepat" meminta α = 1 saat rute ulang, bukan α = 0,5 (review PR #132) | Navigasi tetap mengikuti pilihan pengguna |
| Model rute bawaan Backend kini `ROUTE_SOLVER_PROVIDER=weighted` (weighted A*, dalam proses Cache API): `solver/config.py`, `osm/.env.example`, `scripts/gcp/deploy.sh`. `morl` tetap tersedia lewat variabel yang sama | Deterministik dan tidak bergantung pada registry model |
| Mask abu-abu kembali mengikuti **batas administratif Jakarta** (`jakarta-boundary.json`), bukan persegi wilayah layanan. Label, ikon tempat, jembatan, dan garis jalan heatmap dibatasi di dalam poligon. Titik asal/tujuan (isian, klik peta, saran tempat, lokasi saya) kini juga diperiksa terhadap poligon ([`study-area.ts`](../../src/frontend/src/study-area.ts)) | Peta menunjukkan Jakarta yang sebenarnya. Pemeriksaan titik dengan poligon menjawab separuh temuan P2 pada 16: titik di antara batas dan persegi (mis. −6,30; 106,70, Tangerang Selatan) kini ditolak dengan pesan "di luar wilayah studi (Jakarta)" |

**Batasan.** Backend masih memakai persegi wilayah studi untuk graf jalan, jadi rute di antara dua titik di dalam Jakarta
masih bisa melintas sebentar di luar batas, tempat heatmap tertutup mask.

**Berkas.** [`route-options.ts`](../../src/frontend/src/route-options.ts) (baru, dengan tes),
[`study-area.ts`](../../src/frontend/src/study-area.ts) (baru), [`results-view.ts`](../../src/frontend/src/results-view.ts),
[`map-view.ts`](../../src/frontend/src/map-view.ts), [`main.ts`](../../src/frontend/src/main.ts),
[`compare.ts`](../../src/frontend/src/compare.ts) (`compareToFastest`), [`validation.ts`](../../src/frontend/src/validation.ts),
[`place-combobox.ts`](../../src/frontend/src/place-combobox.ts), [`dom.ts`](../../src/frontend/src/dom.ts) (ikon `clean`),
[`index.html`](../../src/frontend/index.html), [`style.css`](../../src/frontend/src/style.css); Backend:
[`solver/config.py`](../../src/backend/solver/config.py) dan dokumen konfigurasinya; server tiruan
(`mock/server.mjs`) kini membelokkan rute rendah paparan sesuai β agar α = 0 dan α = 0,5 berbeda.

**Menjalankan secara lokal.** Dua pencarian weighted A* yang berjalan bersamaan (ditambah heatmap) bisa memakan lebih
dari 10 detik di mesin lokal. Pastikan `GATEWAY_UPSTREAM_TIMEOUT_S=43` di `src/gateway/.env` (sama dengan
`.env.example` dan Railway); dengan bawaan image (10 s) gateway menjawab 504. Untuk `npm run dev`, batas waktu rute
Frontend dinaikkan lewat `src/frontend/.env.development.local` (`VITE_ROUTE_TIMEOUT_MS=45000`), bukan `.env`, karena
Vitest juga membaca `.env` dan tesnya memeriksa bawaan 12 s.

**Diperiksa.** `tsc -b` bersih, `npm test` (216 tes, 8 baru di `route-options.test.ts`) dan `vite build` lulus. Di peramban
dengan server tiruan: dua permintaan per pencarian, urutan tiga baris, pemilihan rute di peta, penggabungan rute kembar
(skenario `same_route`), catatan pilihan tidak tersedia (skenario `fallback`), mask mengikuti batas, dan titik di
Tangerang Selatan ditolak. Dengan Backend sungguhan (Docker, `ROUTE_SOLVER_PROVIDER=weighted`, `route_policy:
weighted-astar-1`): pencarian jalan kaki −6,2615; 106,7810 → −6,2250; 106,8450 menghasilkan tiga rute (134, 133, 128
menit; ▼ 8,6% untuk dua rute pertama), heatmap padam saat rute tiba, baris paparan satu baris di panel 408 px, dan
ikon paling bersih tampil. Tes Backend tidak dijalankan di mesin ini (dependensi `asyncpg` tidak terpasang); perubahan
Backend hanya nilai bawaan konfigurasi.

## Yang dihapus dan menyentuh kebutuhan desain

Teks berikut dihapus atas permintaan, padahal kode sebelumnya menandainya sebagai pemenuhan kebutuhan pada Bab III.
Peninjau PR #119 meminta keputusan ini dikonfirmasi. Untuk build evaluasi UX ketiga catatan PNF-06, PNF-07, dan RI-09 dinyatakan tetap berlaku dan dikembalikan (16).

| Teks | Kebutuhan | Keadaan sekarang |
|---|---|---|
| Disclaimer di kaki panel ("Nilai paparan adalah estimasi… bukan rekomendasi medis") | PNF-07: disclaimer selalu terlihat | **Dikembalikan (16, 17).** Baris pendek "Estimasi model, bukan saran medis" yang selalu terlihat di atas daftar rute pada hasil rute (kotak selisih paparan dihapus di 18), dengan ⓘ berisi teks lengkap. Rumus perhitungannya tetap di **Tentang indeks** |
| Catatan privasi pencarian tempat ("Nama yang diketik … dikirim ke layanan pencarian lokasi …") | PNF-06: memberi tahu apa yang dikirim ke penyedia geocoding | **Dikembalikan (16, 17).** Dalam pop-up persetujuan sebelum titik pertama dipilih atau dicari; bisa dibaca lagi lewat **Privasi** di kaki panel |
| Catatan privasi navigasi ("Posisi Anda diproses di perangkat ini …") | PNF-06, RI-09 | **Dikembalikan (16, 17).** Dalam pop-up persetujuan yang sama, jadi disetujui sebelum titik dipilih maupun navigasi dimulai. Perilakunya tidak berubah: posisi hanya keluar perangkat saat rute ulang |
| Kredit OpenStreetMap selalu terlihat | Lisensi ODbL OSM | **Selesai (14).** Kredit ada di kaki panel; saat panel tidak terlihat, baris kredit kecil tampil di peta |
| Catatan data lama di hasil rute ("Estimasi terakhir pukul 15.00 WIB. Kondisi sekarang bisa berbeda.") | `data_stale`: memberi tahu bila time window lebih lama dari batas kebaruan | **Dihapus dari hasil rute (18).** Legenda heatmap tetap menulis "Data lebih dari 3 jam lalu." dan jam data tetap ada di **Sumber data dan versi** |
| Kunci peta "Tanpa estimasi / Keyakinan rendah" | Penjelasan arsiran dan area abu-abu pada heatmap | Dihapus dari legenda (10.3). Arsiran keyakinan rendah juga sudah dihapus dari peta (13); area abu-abu (tanpa estimasi) tetap tanpa penjelasan di layar |

## Alat bantu pengembangan

### Menyalakan dan mematikan: variabel lingkungan

Dua alat uji diatur dengan variabel lingkungan di `src/frontend/.env` (contoh di
[`.env.example`](../../src/frontend/.env.example)). Seperti variabel `VITE_` lainnya, nilainya dibaca saat
`npm run dev` dimulai atau saat `npm run build`; setelah mengubahnya, jalankan ulang server pengembangan.

| Variabel | Nilai | Bawaan bila kosong | Mengatur |
|---|---|---|---|
| `VITE_NAV_TEST_PANEL` | `true` / `false` | nyala pada `npm run dev`, mati pada build produksi | Panel **Uji navigasi** selama navigasi (keluar dari / kembali ke rute) |
| `VITE_GPS_SPOOF` | `on` / `off` | nyala pada `npm run dev`, mati pada build produksi | Pemalsu GPS lewat alamat: `?lokasi=` (titik tetap) dan `?simulasi=` (gerak sepanjang rute saat navigasi, beserta `&kecepatan=`) |

- Kedua variabel menerima `true/false`, `on/off`, `1/0`, atau `yes/no` (huruf besar-kecil bebas). Nilai lain atau
  kosong memakai bawaan.
- `VITE_GPS_SPOOF=off` membuat `?lokasi=` dan `?simulasi=` diabaikan: posisi selalu dari GPS perangkat.
- `VITE_NAV_TEST_PANEL` tidak bergantung pada `VITE_GPS_SPOOF`: tombol panel sendiri yang mengganti sumber posisi ke
  simulator saat ditekan, jadi panel tetap berfungsi walau pemalsu GPS mati.
- Untuk build Docker, keduanya tersedia sebagai build arg di [`Dockerfile`](../../src/frontend/Dockerfile)
  (`--build-arg VITE_GPS_SPOOF=on`), mis. untuk build demo atau uji. **Jangan nyalakan untuk situs publik
  sungguhan:** pengguna bisa memalsukan posisinya dan panel uji akan terlihat.
- Contoh: matikan keduanya saat pengembangan untuk melihat aplikasi persis seperti pengguna
  (`VITE_NAV_TEST_PANEL=false` dan `VITE_GPS_SPOOF=off`), atau nyalakan pemalsu GPS di build demo agar presentasi
  bisa memakai `?lokasi=monas&simulasi=normal`.

Modul alat uji dimuat dinamis hanya bila dinyalakan, jadi saat mati kodenya tidak pernah dijalankan di peramban.
Pegangan `window.__map` tetap hanya pada `npm run dev`.

### Lokasi palsu (GPS spoofer): `?lokasi=`

Butuh `VITE_GPS_SPOOF` menyala (bawaan pada `npm run dev`).

Peramban melaporkan satu titik tetap sebagai posisi perangkat. Dipakai oleh penanda posisi, tombol **Lokasi saya**,
**Gunakan lokasi saya sebagai asal**, dan navigasi, sehingga semuanya bisa diuji dari luar Jakarta.

| Nilai | Titik |
|---|---|
| `monas` | Monumen Nasional (−6,1754; 106,8272) |
| `bundaran-hi` | Bundaran HI (−6,1950; 106,8230) |
| `sudirman` | Jl. Jenderal Sudirman (−6,2088; 106,8227) |
| `blok-m` | Blok M (−6,2441; 106,7993) |
| `kota` | Kota Tua (−6,1376; 106,8146) |
| `lat,lon` | Koordinat apa pun, mis. `?lokasi=-6.2,106.8` |

Cara kerjanya: `navigator.geolocation` diganti objek yang selalu menjawab titik itu (akurasi 8 m), satu fix per
detik selama dipantau. Nilai yang tidak dikenal hanya memunculkan peringatan di konsol. Kode:
[`dev-location.ts`](../../src/frontend/src/dev-location.ts), tes [`dev-location.test.ts`](../../src/frontend/src/dev-location.test.ts).

### Simulasi gerak navigasi: `?simulasi=` dan `&kecepatan=`

Butuh `VITE_GPS_SPOOF` menyala (bawaan pada `npm run dev`).

Menggantikan GPS selama navigasi dengan posisi yang bergerak sepanjang rute ([`position-sim.ts`](../../src/frontend/src/position-sim.ts)).
`&kecepatan=<m/s>` mempercepat (bawaan 8 m/s).

| Skenario | Perilaku |
|---|---|
| `normal` | Bergerak mengikuti rute sampai tujuan |
| `keluar` | Menyimpang ±80 m dari rute di 40% perjalanan, lalu mengikuti rute baru |
| `lemah` | Akurasi ±120 m di antara 30% dan 50% perjalanan (peringatan sinyal GPS) |
| `tolak` | Izin lokasi ditolak |
| `tanpa-gps` | Posisi tidak tersedia |

Gabungan yang berguna: `?lokasi=monas&simulasi=normal&kecepatan=25` (posisi awal di Monas, lalu bergerak cepat
sepanjang rute saat navigasi). `?simulasi=` mengambil alih posisi selama navigasi; `?lokasi=` berlaku di luar itu.

### Panel uji keluar rute

Butuh `VITE_NAV_TEST_PANEL` menyala (bawaan pada `npm run dev`). Selama navigasi, kartu **Uji navigasi** tampil di kanan peta (kiri atas di ponsel), dengan satu tombol:

- **Keluar dari rute**: posisi tersimulasi berjalan tegak lurus menjauhi rute sampai ±80 m, lalu menunggu di sana.
  Setelah 10 detik di luar rute spanduk berubah kuning "Kembali ke rute · ±80 m dari rute", pil menampilkan
  "Anda keluar dari rute · Mencari rute baru dari posisi Anda…", dan rute baru diminta dari posisi itu.
- **Kembali ke rute**: berjalan kembali ke rute sebelum rute baru diminta.

Bila navigasi memakai GPS perangkat, tombol pertama kali ditekan mengganti sumber posisi ke simulator di titik rute
saat ini. Tombol mengikuti keadaan simulator: setelah rute baru tiba, ia kembali ke **Keluar dari rute**. Contoh
hasil pada stack lokal: spanduk kuning setelah ±13 detik, rute baru ±4,6 detik kemudian, lalu spanduk hijau lagi.

### Server tiruan: `npm run mock`

Backend tiruan di port 8000 ([`mock/server.mjs`](../../src/frontend/mock/server.mjs)) untuk menguji semua keadaan
tanpa stack lengkap. Ganti skenario dengan `curl "localhost:8000/__mock/scenario?name=<nama>"`; tanpa `name`
untuk melihat daftar dan skenario aktif. (Port 8000 juga dipakai layanan `backend` di Docker Compose; jalankan salah
satu saja.)

| Kelompok | Skenario |
|---|---|
| Rute (`POST /v1/routes`) | `ok`, `fallback`, `stale`, `partial`, `same_route`, `higher`, `no_recommended`, `no_route`, `point_not_on_network`, `point_origin`, `outside_study_area`, `invalid_request`, `rate_limited`, `cache_unavailable`, `route_unavailable`, `upstream_timeout`, `gateway_html`, `timeout` (20 s), `slow` (3 s), `bad_shape`, `bad_json` |
| Heatmap (`GET /v1/exposure-surface`) | `heat_ok`, `heat_stale`, `heat_error`, `heat_slow` (7 s), `heat_empty` |
| Pencarian tempat (`/v1/geocode/*`) | `geo_ok`, `geo_slow`, `geo_unavailable`, `geo_rate_limited`, `geo_gateway_html`, `geo_bad_shape`, `geo_timeout` |

Skenario `slow` cocok untuk memeriksa perbaikan P2 di bagian 14 (hapus tujuan selagi pencarian berjalan).

### Lain-lain

- `window.__map`: objek peta MapLibre, untuk memeriksa lapisan dan sumber dari konsol.
- [`scripts/build_frontend_logo.py`](../../scripts/build_frontend_logo.py): membuat ulang PNG logo dari `public/logo-source.jpg`.
- [`scripts/build_frontend_landmarks.py`](../../scripts/build_frontend_landmarks.py): memperbarui `landmarks.json`.

## Menjalankan secara lokal

Frontend saja (dengan server tiruan):

```
cd src/frontend
npm install
npm run mock        # terminal 1, port 8000
npm run dev         # terminal 2, http://localhost:5173
```

Dengan stack lengkap (Docker Compose), frontend diarahkan ke gateway: `BACKEND_URL=http://localhost:8081 npm run dev`.
Agar rute dan heatmap berisi data, database lokal perlu graf jalan, model terdaftar, dan cache polusi:

1. `docker compose up -d postgres minio model_registry backend cache_api gateway data_worker`
2. Graf jalan: `docker compose --profile tools run --rm seed_graph` (jakarta-20261005, 299.067 simpul, 373.352 ruas).
3. Model: letakkan bundel model spasial PM2.5 dan NO2 di `./.local-models/` (diabaikan git; tersedia di bucket
   model GCP `incoming/spatial/<pm25|no2>/<versi>/`), lalu `docker compose --profile tools run --rm register_models`.
   Model rute dibuat dari set TI-AI-09 di repositori. Ketiganya terdaftar dan dipromosikan ke `production`.
4. Pastikan `.env` lokal sesuai `.env.example`, terutama `src/model_registry/.env` (`MLFLOW_ARTIFACT_ROOT=mlflow-artifacts:/`,
   `MLFLOW_ARTIFACTS_DESTINATION`, kunci MinIO) dan `src/data_worker/.env` (`DOWNSCALE_WRITE_CACHE=1` beserta pengaturan
   `SPATIAL_*`). Tanpa `DOWNSCALE_WRITE_CACHE=1` cache polusi tidak pernah terisi dan rute menjawab
   "Rute belum dapat dicari" (503 `cache_unavailable`).
5. Data Worker mengisi cache pada siklus pertama (±14 menit), lalu setiap jam pada menit ke-15.

Catatan: model rute yang terdaftar hanya untuk sepeda, jadi rute jalan kaki selalu memakai metode cadangan
(rute tercepat).

## Verifikasi

- `npm test` di `src/frontend`: **202 tes lulus** pada commit tanggapan review (197 pada akhir putaran kedua;
  putaran berikutnya menambah tes saran di luar Jakarta, label keyakinan, simulator keluar rute, dan spanduk
  keluar rute), termasuk tes untuk bahasa
  ([`i18n.test.ts`](../../src/frontend/src/i18n.test.ts)), nama jalan
  ([`route-names.test.ts`](../../src/frontend/src/route-names.test.ts)), format tanggal
  ([`format.test.ts`](../../src/frontend/src/format.test.ts)), pesan galat umum
  ([`errors.test.ts`](../../src/frontend/src/errors.test.ts)), dan lokasi pengembangan
  ([`dev-location.test.ts`](../../src/frontend/src/dev-location.test.ts)).
  `contract.test.ts` tidak diubah dan lulus.
- `npm run build`: berhasil. Peringatan ukuran chunk > 500 kB sudah ada sebelumnya (MapLibre).
- Peramban, pada stack lokal lengkap (Docker Compose dengan graf jalan, model rute dan model spasial terdaftar,
  dan cache polusi terisi): pencarian rute jalan kaki dan sepeda, pemilihan baris rute, heatmap dan legenda,
  pergantian bahasa saat hasil tampil, tombol × dan Escape, galat saat cache kosong, navigasi dengan
  `?lokasi=monas`. Desktop dan 375 × 812 px.

- Putaran kedua: dicek dengan skrip di halaman (alur pencarian, navigasi dengan `?lokasi=monas&simulasi=normal`,
  permintaan kamera, urutan lapisan peta, lembar bawah dengan pointer tersimulasi, popup, tooltip) dan tangkapan
  layar headless Chrome pada 1280 × 720 dan 390 px. Peta vektor tidak selalu tergambar di Chrome headless, jadi
  tampilan peta itu sendiri (garis rute navigasi, landmark) diperiksa lewat data lapisan, bukan gambar.

- Tanggapan review PR #119: setiap temuan diperiksa di peramban terhadap stack lokal lengkap; hasilnya di tabel
  bagian 14.

**Belum diuji:** navigasi di jalan sungguhan dengan GPS ponsel, gerakan tarik dan jentik pada layar sentuh
sungguhan, dan pembaca layar sungguhan (NVDA/VoiceOver); yang diperiksa hanyalah atribut ARIA dan teks yang
dihasilkan.
