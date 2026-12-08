# AlapHD

Aplikasi desktop dan CLI untuk memotong (*trim*) video tanpa re-encoding (*lossless stream copy*) menggunakan FFmpeg, disertai verifikasi spesifikasi teknis sebelum dan sesudah pemotongan via FFprobe.

## Download (Windows `.exe`)

Untuk pengguna umum (tanpa perlu install Python, VS Code, atau FFmpeg secara manual):

1. Buka halaman **[Releases Terbaru](https://github.com/ralfarris/AlapHD/releases/latest)**
2. Unduh file **`AlapHD.exe`**
3. Jalankan langsung dengan klik dua kali (`FFmpeg` dan `FFprobe` sudah dibundel di dalam `.exe`)

> **Catatan Windows SmartScreen**: Jika muncul peringatan *"Windows protected your PC"* karena aplikasi belum memiliki sertifikat berbayar, klik **More info** lalu **Run anyway**.

## Fitur Utama

- **Lossless Stream Copy (`-c:v copy -c:a copy`)**: Paket video dan audio disalin langsung dari kontainer asli ke kontainer baru tanpa proses decode/encode ulang. Resolusi, frame rate, bitrate, pixel format, color space, dan audio tetap 100% identik tanpa *generation loss*.
- **Faststart (`-movflags +faststart`)**: Memindahkan atom `moov` ke awal file MP4 agar pemutar web dan mobile (seperti TikTok atau browser) dapat langsung memutar video tanpa menunggu seluruh file terunduh.
- **Verifikasi Spesifikasi Otomatis**: Menjalankan `ffprobe` pada file input dan output, lalu menampilkan tabel perbandingan detail (container, durasi, ukuran file, bitrate, codec, resolusi, aspect ratio, FPS, `pix_fmt`, color metadata, dan konfigurasi audio).

## Prasyarat

- **Python 3.9+**
- **FFmpeg & FFprobe** tersedia di `PATH` sistem (atau pada path fallback yang tercantum di `FFMPEG_FALLBACKS` / `FFPROBE_FALLBACKS` di dalam `preserve_video.py`).

## Cara Penggunaan

### 1. Aplikasi Desktop (GUI)

Jalankan aplikasi desktop langsung dari Python:

```bash
python app.py
```

Fitur GUI:
- Pilih video sumber dan lokasi output melalui dialog file.
- Inspeksi otomatis resolusi, FPS, durasi, dan ukuran file via `ffprobe`.
- Atur waktu mulai (`Mulai`) dan opsional waktu selesai (`Selesai` atau `Sampai akhir video`), format detik atau `HH:MM:SS`.
- Toggle optimasi `-movflags +faststart`.
- Tabel perbandingan spesifikasi asli vs output dan log perintah FFmpeg.
- Tombol **Atur FFmpeg / Atur FFprobe** jika executable tidak terdeteksi otomatis.

### 2. Mode CLI (`preserve_video.py`)

```bash
python preserve_video.py [start_time] [input_file] [output_file]
```

### Parameter

| Posisi | Nama | Keterangan | Default |
| :--- | :--- | :--- | :--- |
| 1 | `start_time` | Waktu mulai potong (detik atau format `HH:MM:SS`) sampai akhir video | `"1.57"` |
| 2 | `input_file` | Path file video sumber | Path default di `main()` (`c:\Users\meuti\OneDrive\Desktop\AnggaEdit\...`) |
| 3 | `output_file` | Path file video hasil trim | `Saber_Alter_vs_Berserker_4K_60FPS_trimmed.mp4` di `base_dir` |

### Contoh

```bash
# Memotong video mulai detik ke-117 (1m57s) hingga selesai
python preserve_video.py 117 input_4k.mp4 output_trimmed.mp4

# Menggunakan format timestamp HH:MM:SS
python preserve_video.py 00:01:57 input_4k.mp4 output_trimmed.mp4
```

## Alur Kerja Script

1. **Locate Tools**: Mencari executable `ffmpeg` dan `ffprobe` dari `PATH` atau daftar fallback.
2. **Probe Input (`[1/4]`)**: Mengambil metadata JSON video asli dengan `ffprobe -v error -show_format -show_streams -of json`.
3. **Stream Copy Trim (`[2/4]`)**: Menjalankan perintah:
   ```bash
   ffmpeg -y -ss <start_time> -i <input_file> -c:v copy -c:a copy -movflags +faststart <output_file>
   ```
4. **Probe Output (`[3/4]`)**: Memeriksa ulang spesifikasi file hasil trim.
5. **Comparison Report (`[4/4]`)**: Mencetak tabel perbandingan antara video asli dan hasil trim beserta catatan teknis.

## Catatan Teknis & Batasan

- **Batasan Keyframe (GOP)**: Karena tidak melakukan decode/re-encode, pemotongan video hanya bisa dimulai pada *keyframe* (I-frame/IDR) terdekat sebelum `start_time`. Titik potong bisa bergeser beberapa detik/milidetik tergantung jarak antar-keyframe di video sumber.
- **Kompresi Platform Tujuan**: Script ini menjamin file lokal hasil trim tidak mengalami penurunan kualitas. Jika video diunggah ke platform seperti TikTok atau Instagram, kompresi ulang di sisi server platform tetap bergantung pada kebijakan masing-masing platform.
- **Path Default**: Variabel `base_dir` di fungsi `main()` masih mengarah ke direktori lokal tertentu; selalu sertakan argumen `input_file` dan `output_file` saat memproses file lain.
