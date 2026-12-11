# Roadmap Pengembangan MVP & Checklist Pengujian (QA) — FrameDen Studio

## 1. Roadmap Implementasi Bertahap (8 Minggu)

### Minggu 1 – 2: Fondasi Mesin Suara & Persiapan Dataset Pribadi
* Menyiapkan lingkungan Python 3.10+, PyTorch dengan dukungan CUDA, dan menginstal mesin TTS pilihan (**GPT-SoVITS** atau **OpenVoice**).
* Merekam sampel suara pribadi dalam lingkungan tenang (mikrofon jarak 15–20 cm, format WAV 44.1kHz/24-bit), memotong bagian hening berlebih, dan menyiapkan transkrip akurat.
* Menguji kualitas kloning suara dalam Bahasa Indonesia dan menyesuaikan parameter inferensi (*top_k*, *top_p*, *temperature*).

### Minggu 3 – 4: Backend FastAPI, Smart Script Parser & Auto-Mastering DSP
* Mengaktifkan kerangka `starter-repo/services/api-gateway` beserta database SQLite/PostgreSQL (`framedenstudio.db`).
* Menguji dan memperkaya `script_parser.py` serta `lexicon.json` dengan berbagai kasus naskah Bahasa Indonesia (angka besar, tanggal, singkatan, istilah teknologi).
* Mengimplementasikan rantai `audio_dsp.py` dan memverifikasi hasil normalisasi suara berada tepat pada **-14.0 LUFS**.
* Menghubungkan worker GPU ke antrean Redis.

### Minggu 5 – 6: Antarmuka Studio Web (Next.js) & Voice Vault
* Membangun halaman manajemen profil suara (**Voice Vault**).
* Membangun editor naskah berbasis blok kalimat dengan komponen *waveform* (**Wavesurfer.js**) dan tombol *Regenerate Block*.
* Menambahkan indikator progres *real-time* (via Server-Sent Events / polling status job).

### Minggu 7 – 8: Smart Caching, Ekspor SRT & Uji Produksi Penuh
* Mengaktifkan pemeriksaan `SHA-256` per blok agar pengeditan teks sebagian tidak memicu render ulang seluruh proyek.
* Membangun generator file `.srt` otomatis berdasarkan durasi milidetik tiap blok.
* Uji coba produksi penuh: membuat 3 naskah konten asli hingga menghasilkan audio master dan mengujinya di perangkat lunak *video editing*.

---

## 2. QA Test Checklist (Modul Audio Studio MVP)

Gunakan daftar periksa berikut sebelum menyatakan Modul Audio **FrameDen Studio** siap digunakan untuk produksi harian:

| ID Test | Skenario Pengujian | Hasil yang Diharapkan (Expected Result) | Status |
| :--- | :--- | :--- | :--- |
| **QA-01** | Unggah sampel suara berdurasi < 3 detik atau format non-audio di Voice Vault. | Sistem menolak unggahan dan menampilkan pesan validasi yang jelas tanpa membuat aplikasi *crash*. | [x] |
| **QA-02** | Input naskah dengan angka & mata uang: `"Harganya Rp250.500 atau diskon 15%."` | `script_parser.py` mengubahnya menjadi `"Harganya dua ratus lima puluh ribu lima ratus rupiah atau diskon lima belas persen."` | [x] |
| **QA-03** | Input naskah dengan istilah di `lexicon.json` (misal: `"API"`, `"AI"`, `"UI/UX"`). | Teks ternormalisasi sesuai ejaan fonetik di kamus sehingga pelafalan TTS terdengar natural. | [x] |
| **QA-04** | Edit 1 kalimat pada proyek berisi 20 blok, lalu klik *Render All*. | Hanya 1 blok yang diubah yang diproses ulang oleh GPU; 19 blok lainnya langsung menggunakan file dari `block_cache`. | [x] |
| **QA-05** | Gabungkan 10 blok audio menjadi file master dan ukur *loudness* dengan FFmpeg `ebur128`. | Integrated loudness berada pada rentang **-14.5 LUFS hingga -13.5 LUFS** dan tidak ada *audio clipping* (> -1.0 dBTP). | [x] |
| **QA-06** | Periksa sinkronisasi file `.srt` hasil ekspor terhadap file audio master `.wav`. | Waktu mulai dan selesai setiap baris takarir cocok dengan awal dan akhir ucapan tiap kalimat (selisih < 50 ms). | [x] |
| **QA-07** | Simulasi GPU sibuk dengan mengirim 15 permintaan render blok bersamaan. | Antrean Redis memproses tugas secara berurutan tanpa error *CUDA Out-Of-Memory*. | [ ] |

> **Catatan QA-07 (status sebagian, belum dicentang):** bagian antrean sudah terbukti. Test `test_qa07_fifteen_jobs_run_one_at_a_time_in_order`
> memastikan 15 job diproses satu per satu (tidak pernah ada dua sintesis bersamaan), berurutan FIFO, satu job yang gagal dengan
> "CUDA out of memory" tidak menghentikan antrean, dan cache CUDA dilepas setelah setiap job. Uji langsung pada server dengan worker
> mock juga menerima 15 permintaan serentak tanpa error HTTP dan semuanya selesai. **Yang belum terbukti:** tidak adanya CUDA OOM
> sungguhan, karena butuh GPU dan bobot GPT-SoVITS. Centang item ini setelah diuji di mesin GPU.
