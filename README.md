# Blur Video

Aplikasi desktop Windows untuk memburamkan area tertentu pada video dan, bila diperlukan, menambahkan subtitle dari file `.srt`. Pemrosesan video dilakukan menggunakan FFmpeg.

## Screenshot

![Tampilan aplikasi Blur Video saat mengatur blur dan subtitle](screenshots/app-preview.png)

## Persyaratan

- Windows dan Python 3.8 atau lebih baru.
- `ffmpeg` dan `ffprobe`, tersedia di `PATH` atau diletakkan di folder yang sama dengan `app.py`.
- Build FFmpeg yang mendukung filter `subtitles`/libass dan encoder `libx264` untuk pemrosesan watermark, subtitle, dan video.

Aplikasi tidak mengunduh atau memasang dependensi secara otomatis.

## Menjalankan

Jalankan `Jalankan.bat` atau buka terminal di folder aplikasi dan jalankan:

```powershell
python app.py
```

## Menggunakan

Panel aplikasi dibagi menjadi pengaturan di kiri (60%) dan preview di kanan (40%). Preview menyesuaikan ukuran panel saat jendela diubah ukurannya dengan tetap menjaga rasio video. Timeline berada tepat di bawah preview; pengaturan di kiri dapat digulir jika ruang jendela terbatas.

1. Klik **Pilih video**. Format yang ditampilkan aplikasi: MP4, MKV, MOV, AVI, WebM, dan M4V.
2. Jika ingin memburamkan bagian video, geser timeline atau ketik waktu pada kotak di sampingnya lalu tekan Enter untuk menuju frame yang diinginkan. Format yang diterima: detik (misalnya `90.5`), `MM:SS`, atau `HH:MM:SS`. Setelah itu, seret mouse pada preview untuk memilih area blur. Blur bersifat opsional.
3. Aktifkan **Cermin video (horizontal)** jika video harus dibalik kiri-kanan. Pencerminan ditampilkan pada preview dan diterapkan pada video hasil. Fitur ini juga dapat diproses tanpa memilih area blur.
4. Untuk watermark, masukkan teks pada bagian **Watermark**, pilih font dan atur opasitas. Daftar font menampilkan contoh teks watermark dengan masing-masing font. Aktifkan **Atur posisi**, lalu seret tanda bidik pada preview ke lokasi yang diinginkan. Centang **Horizontal center** untuk mengunci posisi horizontal di tengah video. Posisi awal watermark berada di dekat sudut kanan atas.
5. Jika ingin menambahkan subtitle tanpa blur atau bersama efek lain, buka tab **Subtitle 1** lalu klik **Pilih file .srt**. Untuk dua bahasa, buka tab **Subtitle 2** dan pilih file kedua. Kedua tab memiliki tata letak dan kontrol yang sama. Pemilih font menampilkan setiap nama font dengan bentuk hurufnya sendiri, dilengkapi field pencarian, dan daftar font dapat digulir menggunakan roda mouse atau scrollbar. Masing-masing subtitle dapat memiliki ukuran (12–72 px), gaya tebal/miring, warna teks, ketebalan kontur desimal (0–10 px; default 1 px), warna kontur, dan posisi sendiri. Klik **Hapus** pada tab yang sesuai untuk melepas subtitle.
6. Aktifkan **Atur posisi** pada bagian subtitle, lalu seret tanda bidik ke lokasi subtitle. Tanda bidik menunjukkan titik tengah blok teks. Centang **Horizontal center** untuk mengunci posisi horizontal subtitle di tengah video. Pengaturan posisi watermark dan subtitle dilakukan bergantian. Geser timeline atau ketik waktu untuk memeriksa hasil pada waktu yang berbeda.
7. Periksa preview, klik **Proses video**, lalu pilih lokasi penyimpanan. Secara default ekspor berjalan tanpa segmen. Aktifkan **Pakai segmen** jika ingin dapat melanjutkan ekspor setelah gagal; proses ini sedikit lebih lambat. Jika ruang penyimpanan habis saat memakai segmen, kosongkan ruang lalu klik **Lanjutkan ekspor**. Checkpoint juga tersedia kembali setelah aplikasi dibuka ulang dan video sumber yang sama dipilih. Ekspor tanpa segmen harus diulang dari awal jika gagal.

Watermark dan subtitle dirender langsung ke dalam video, bukan disimpan sebagai track terpisah. Urutan layer dari bawah ke atas adalah blur, watermark, lalu subtitle. Preview dan ekspor menggunakan filter yang sama; preview hanya ditampilkan pada ukuran yang lebih kecil, sedangkan hasil akhir juga dipengaruhi pengaturan encoding.

## Hasil video

Secara default, nama hasil berakhiran `.mkv` dan video dienkode sebagai H.264 dengan preset `ultrafast`. Opsi **Lossless** nonaktif secara default dan aplikasi menggunakan CRF 18 untuk menghasilkan file yang biasanya lebih kecil. Jika diaktifkan, aplikasi menggunakan CRF 0 untuk menjaga kualitas frame hasil filter, dengan konsekuensi ukuran file dapat lebih besar. Audio disalin tanpa encode ulang.

Blur, watermark, subtitle, dan pencerminan memerlukan encode ulang video. Secara default, ekspor tidak dibagi menjadi segmen dan menghasilkan file langsung. Jika **Pakai segmen** diaktifkan, video diproses dalam segmen lima menit agar dapat dilanjutkan tanpa mengulang segmen yang sudah selesai. Segmen serta berkas subtitle/watermark sementara disimpan di folder `<file-hasil>.resume` dan otomatis dibersihkan setelah hasil akhir berhasil digabungkan. Penggabungan memerlukan ruang kosong tambahan yang kira-kira sebesar ukuran hasil akhir. File frame preview disimpan di folder `.temp` dalam folder aplikasi dan dibersihkan setelah digunakan atau saat aplikasi ditutup.

## Pemecahan masalah

- Jika aplikasi memberi peringatan bahwa FFmpeg tidak ditemukan, pastikan `ffmpeg` dan `ffprobe` tersedia di `PATH` atau berada di folder aplikasi, lalu jalankan ulang.
- Jika pemrosesan subtitle gagal, pastikan build FFmpeg memiliki dukungan libass/filter `subtitles`. Pemrosesan video juga memerlukan encoder `libx264`.
