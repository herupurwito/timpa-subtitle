# Blur Video

Aplikasi desktop Windows untuk memburamkan area tertentu pada video dan, bila diperlukan, menambahkan subtitle dari file `.srt`. Pemrosesan video dilakukan menggunakan FFmpeg.

## Screenshot

![Tampilan aplikasi Blur Video saat mengatur blur dan subtitle](screenshots/app-preview.png)

## Persyaratan

- Windows dan Python 3.8 atau lebih baru.
- `ffmpeg` dan `ffprobe`, tersedia di `PATH` atau diletakkan di folder yang sama dengan `app.py`.
- Build FFmpeg yang mendukung filter `subtitles`/libass dan encoder `libx264` untuk pemrosesan subtitle dan video.

Aplikasi tidak mengunduh atau memasang dependensi secara otomatis.

## Menjalankan

Jalankan `Jalankan.bat` atau buka terminal di folder aplikasi dan jalankan:

```powershell
python app.py
```

## Menggunakan

1. Klik **Pilih video**. Format yang ditampilkan aplikasi: MP4, MKV, MOV, AVI, WebM, dan M4V.
2. Jika ingin memburamkan bagian video, geser timeline ke frame yang diinginkan lalu seret mouse pada preview untuk memilih area blur. Blur bersifat opsional.
3. Aktifkan **Cermin video (horizontal)** jika video harus dibalik kiri-kanan. Pencerminan ditampilkan pada preview dan diterapkan pada video hasil. Fitur ini juga dapat diproses tanpa memilih area blur.
4. Jika ingin menambahkan subtitle tanpa blur atau bersama blur, klik **Pilih file .srt**. Pemilih font menampilkan setiap nama font dengan bentuk hurufnya sendiri dan daftar font dapat digulir menggunakan roda mouse atau scrollbar. Anda juga dapat memilih ukuran (12–72 px), gaya tebal/miring, warna teks, ketebalan kontur (0–10 px; default 1 px), dan warna kontur. Klik **Hapus** untuk melepas subtitle.
5. Aktifkan **Atur posisi**, lalu seret tanda bidik ke lokasi subtitle. Tanda bidik menunjukkan titik tengah blok teks. Geser timeline untuk memeriksa subtitle pada waktu yang berbeda.
6. Periksa preview, klik **Proses video**, lalu pilih lokasi penyimpanan. Proses dapat dibatalkan dengan tombol **Batalkan**.

Subtitle dirender langsung ke dalam video, bukan disimpan sebagai track terpisah. Jika blur digunakan, subtitle diletakkan di atas gambar yang sudah diburamkan. Preview dan ekspor menggunakan filter yang sama; preview hanya ditampilkan pada ukuran yang lebih kecil, sedangkan hasil akhir juga dipengaruhi pengaturan encoding.

## Hasil video

Secara default, nama hasil berakhiran `.mkv` dan video dienkode sebagai H.264 dengan preset `ultrafast`. Opsi **Lossless** nonaktif secara default dan aplikasi menggunakan CRF 18 untuk menghasilkan file yang biasanya lebih kecil. Jika diaktifkan, aplikasi menggunakan CRF 0 untuk menjaga kualitas frame hasil filter, dengan konsekuensi ukuran file dapat lebih besar. Audio disalin tanpa encode ulang.

Blur, subtitle, dan pencerminan memerlukan encode ulang video. File frame preview sementara disimpan di folder `.temp` dalam folder aplikasi dan dibersihkan saat aplikasi ditutup.

## Pemecahan masalah

- Jika aplikasi memberi peringatan bahwa FFmpeg tidak ditemukan, pastikan `ffmpeg` dan `ffprobe` tersedia di `PATH` atau berada di folder aplikasi, lalu jalankan ulang.
- Jika pemrosesan subtitle gagal, pastikan build FFmpeg memiliki dukungan libass/filter `subtitles`. Pemrosesan video juga memerlukan encoder `libx264`.
