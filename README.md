# Blur Video

Aplikasi desktop Windows sederhana untuk menutupi area video dengan efek blur menggunakan FFmpeg.

## Menjalankan

1. Pastikan Python 3.8+ dan FFmpeg tersedia di `PATH` (`ffmpeg` dan `ffprobe`).
2. Jalankan `Jalankan.bat` atau `python app.py`.
3. Pilih video, geser timeline ke waktu saat teks terlihat, lalu seret mouse pada pratinjau untuk memilih area.
4. Atur kekuatan blur. Jika perlu, pilih file subtitle `.srt`, lalu pilih font, ukuran, gaya tebal/miring, dan warna.
5. Centang **Atur posisi**, lalu seret tanda bidik di preview ke titik tengah teks subtitle yang diinginkan. Geser timeline untuk melihat frame video lain.
6. Tekan **Proses video**, lalu pilih lokasi untuk menyimpan hasil.

Secara default, video diekspor sebagai Matroska (`.mkv`) dengan encode H.264 lossless dan preset `ultrafast`. Ini menghindari kehilangan kualitas akibat kompresi video, tetapi ukuran file dapat lebih besar. Hilangkan centang **Lossless** untuk encode CRF 18 yang lebih kecil dan biasanya lebih cepat. Audio disalin tanpa encode ulang.

Preview menampilkan frame dengan area blur dan subtitle sesuai pengaturan saat ini. Filter yang sama digunakan untuk preview dan ekspor; perbedaan visual hanya dari ukuran preview yang diperkecil dan encoding output. Saat mode **Atur posisi** aktif, titik bidik menunjukkan titik tengah blok teks subtitle. Pemrosesan subtitle memerlukan build FFmpeg dengan filter `subtitles`/libass.

Geser timeline untuk melihat frame pada waktu lain. Preview diperbarui setelah jeda singkat saat menggeser; area blur yang sudah dipilih tetap melekat ke gambar saat jendela diubah ukurannya atau dimaksimalkan. Frame pratinjau sementara disimpan di `.temp` di dalam folder proyek dan dihapus saat aplikasi ditutup. Aplikasi tidak mengunduh atau memasang library tambahan.
