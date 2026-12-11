# Product Requirements Document (PRD)
## FrameDen Studio (`framedenstudio`) — Multimodal AI Content Creation Studio

| Atribut Dokumen | Detail |
| :--- | :--- |
| **Nama Produk** | FrameDen Studio (`framedenstudio`) |
| **Versi Dokumen** | v1.0 (MVP Audio + Arsitektur Ekspansi Visual) |
| **Status** | Approved for Development |
| **Stack Utama** | Python (FastAPI, PyTorch, FFmpeg), TypeScript (Next.js), Redis, SQLite/PostgreSQL |
| **Target Pengguna** | Kreator Konten, Produser Video Edukasi/Storytelling, Affiliate Marketer |

---

## 1. Latar Belakang & Tujuan Produk

### 1.1 Masalah yang Diselesaikan
Kreator konten modern menghadapi tiga tantangan utama saat memproduksi konten audio-visual secara konsisten:
1. **Risiko Hak Cipta & Keterbatasan Suara AI Publik:** Penggunaan suara *text-to-speech* (TTS) generik sering terdengar robotik, seragam dengan ribuan kanal lain, atau berisiko terkena pembatasan monetisasi jika dianggap konten massal tanpa orisinalitas.
2. **Inefisiensi Proses Produksi:** Merekam ulang suara secara manual setiap kali ada revisi naskah memakan waktu lama, membutuhkan ruang kedap suara setiap saat, dan menghasilkan kualitas audio yang tidak konsisten antar-hari.
3. **Fragmentasi Alat Produksi:** Kreator harus berpindah-pindah antar banyak aplikasi (penulis naskah, generator suara, DAW *editing* audio, generator gambar, dan *video editor*) sehingga alur kerja lambat.

### 1.2 Visi & Solusi Produk
Membangun **aplikasi studio kreatif modular (`framedenstudio`)** yang menggabungkan kloning suara pribadi (*personal voice cloning*), pembuatan gambar AI, dan generasi/penyuntingan video dalam satu alur kerja berbasis blok adegan (*Scene-Based Workflow*).

* **Keamanan Monetisasi:** Sampel suara berasal dari rekaman pita suara pemilik proyek sendiri, didukung oleh mesin AI berlisensi terbuka yang mengizinkan penggunaan komersial (MIT / Apache 2.0).
* **Pendekatan Modular Bertahap:** Pengembangan difokuskan terlebih dahulu pada **Modul Audio Studio (MVP)** hingga mencapai kualitas siap siar (*broadcast-ready*), sebelum membuka **Modul Gambar** dan **Modul Video** di atas fondasi database serta antrean kerja yang sama.

---

## 2. Target Pengguna & Persona

* **Persona Utama — Solo Content Creator / Educator:**
  * Membuat video berdurasi pendek (Reels/Shorts/TikTok) maupun panjang (YouTube) secara rutin.
  * Ingin menggunakan identitas suaranya sendiri tanpa harus merekam ulang setiap kata, serta ingin menggabungkan ilustrasi visual AI dan *auto-subtitle* dalam satu ruang kerja.

---

## 3. Ruang Lingkup Fitur (Functional Requirements)

### FASE 1 (MVP): Modul Audio & Voice Cloning Studio

#### FR-1.1: Voice Vault (Manajemen Profil Suara Pribadi)
* **Deskripsi:** Sistem untuk menyimpan, mengelola, dan memilih profil karakteristik suara pengguna tanpa perlu mengunggah ulang sampel audio di setiap proyek.
* **Spesifikasi:**
  * Mendukung unggah sampel audio referensi format `.wav` (minimal 16-bit, 24kHz/44.1kHz, mono/stereo).
  * Ekstraksi *speaker embedding* / *reference latent* otomatis saat profil dibuat.
  * Mendukung pembuatan beberapa preset gaya bicara dari suara yang sama (misal: *Narasi Edukasi*, *Storytelling Emosional*, *Review Produk Enerjik*).
  * Validasi kualitas sampel otomatis (mendeteksi durasi terlalu pendek < 3 detik atau terlalu panjang > 30 detik untuk *zero-shot reference*).

#### FR-1.2: Smart Script Parser & Normalisasi Teks Bahasa Indonesia
* **Deskripsi:** Memecah naskah panjang menjadi unit kalimat pendek (*SceneBlock*) agar model TTS menghasilkan intonasi yang stabil dan tidak kehabisan napas.
* **Spesifikasi:**
  * Pemecahan otomatis berdasarkan tanda baca akhir kalimat (`.`, `?`, `!`) dan pemisah paragraf (`\n\n`).
  * Konversi angka, nominal mata uang (`Rp150.000` -> `seratus lima puluh ribu rupiah`), persentase (`45%` -> `empat puluh lima persen`), dan simbol umum menjadi teks ejaan.
  * Dukungan **Kamus Pelafalan Kustom (`lexicon.json`)** untuk memperbaiki cara baca singkatan atau istilah bahasa Inggris (misal: `UI/UX` -> `yu ai yu eks`, `AI` -> `e ai`).
  * Pengguna dapat menambah, menghapus, menggabungkan (*merge*), atau memecah (*split*) blok kalimat secara manual di editor.

#### FR-1.3: Block-Level TTS Synthesis & Smart Caching
* **Deskripsi:** Mengubah setiap blok teks menjadi audio secara asinkron dengan mekanisme *caching* berbasis *hash*.
* **Spesifikasi:**
  * Kontrol parameter per blok maupun global: Kecepatan bicara (*Speed*: `0.75x – 1.5x`), Variasi nada/ekspresi (*Temperature/Prosody*), dan Durasi jeda setelah blok (*Pause After*: default `350 ms` untuk titik, `650 ms` untuk ganti paragraf).
  * **Smart Hash Caching:** Sistem menghitung `SHA-256` dari gabungan `(teks_ternormalisasi + voice_profile_id + speed + seed)`. Jika pengguna hanya mengedit 1 kalimat dari 50 blok naskah, sistem hanya merender ulang 1 blok tersebut.
  * Pemutar *waveform* interaktif pada setiap blok untuk pratinjau cepat sebelum penggabungan akhir.

#### FR-1.4: Auto-Mastering DSP Studio
* **Deskripsi:** Memproses gabungan seluruh blok audio mentah menjadi satu trek audio master yang bersih, konsisten, dan siap unggah.
* **Spesifikasi:**
  * Penyambungan antar-blok menggunakan *micro-crossfade* (`10–20 ms`) untuk menghilangkan bunyi klik (*pop/click*).
  * Rantai pemrosesan sinyal digital (DSP):
    1. *High-Pass Filter* (memotong gemuruh frekuensi rendah di bawah `80 Hz`).
    2. *Noise Gate / Denoise* ringan untuk menjaga keheningan antar-kalimat tetap bersih.
    3. *Vocal EQ & Compressor* (rasio `3:1`) agar dinamika suara rata dan jelas terdengar di speaker ponsel.
    4. *Loudness Normalization* terkunci di **-14.0 LUFS** dengan *True Peak* maksimal **-1.0 dBTP** (standar YouTube & platform sosial).

#### FR-1.5: Ekspor Audio Master & Auto-Subtitle (`.srt`)
* **Deskripsi:** Menghasilkan paket keluaran siap pakai untuk tahap produksi berikutnya.
* **Spesifikasi:**
  * Ekspor audio master dalam format **WAV (24-bit PCM)** dan **MP3 (320 kbps)**.
  * Generator otomatis file takarir **`.srt`** dengan *timestamp* akurat yang dihitung dari durasi aktual setiap blok audio ditambah jeda (*pause*) di antaranya.

---

### FASE 2 (Pengembangan): Modul AI Image Generation

#### FR-2.1: Scene-to-Image Prompt Generator & Asset Slot
* Setiap `SceneBlock` yang sudah memiliki teks narasi dan durasi audio dilengkapi slot visual (`image_asset_id`).
* Pengguna dapat menuliskan *prompt* visual secara manual atau menggunakan bantuan LLM untuk menerjemahkan isi narasi blok menjadi deskripsi adegan visual.

#### FR-2.2: Konsistensi Gaya & Karakter (*Style & Seed Lock*)
* Menyimpan konfigurasi *Style Preset* (misal: *3D Pixar Style*, *Cinematic Realistic*, *Flat Vector Illustration*), rasio aspek (`9:16` untuk Shorts/TikTok, `16:9` untuk YouTube), dan nilai *Seed* tingkat proyek agar seluruh gambar dalam satu video memiliki estetika yang seragam.

---

### FASE 3 (Pengembangan): Modul AI Video Generation & Editor

#### FR-3.1: Image-to-Video & Motion Synthesis
* Mengubah gambar statis pada setiap `SceneBlock` menjadi klip video bergerak (durasi 3–5 detik) menggunakan model video generatif (*Wan / CogVideoX / HunyuanVideo* atau efek kamera *Ken Burns Pan & Zoom* untuk mode ringan).

#### FR-3.2: Multi-Track Timeline Editor & Auto-Assembly
* Antarmuka *timeline* ringan di browser untuk mengatur urutan klip, memotong durasi, menambahkan transisi, dan menyisipkan musik latar (*BGM*).
* **Auto-Ducking:** Volume musik latar otomatis turun (`-18 dB`) saat trek narasi suara pengguna berbicara, dan naik kembali saat jeda.
* **FFmpeg Render Engine:** Merakit trek video, audio master (-14 LUFS), musik latar, dan *burned-in subtitle* menjadi file `.mp4` (1080p 30/60fps).

---

## 4. Non-Functional Requirements (NFR)

1. **Isolasi Memori GPU (VRAM Management):**
   * Worker Audio, Gambar, dan Video harus berjalan sebagai proses terpisah dengan antrean Redis terisolasi (`queue:audio`, `queue:image`, `queue:video`) serta melepas *cache* CUDA (`torch.cuda.empty_cache()`) setelah tugas selesai agar berjalan stabil pada GPU konsumen (VRAM 6–12 GB).
2. **Kepatuhan Lisensi Komersial:**
   * Seluruh pustaka inti dan bobot model bawaan yang direkomendasikan untuk produksi wajib mendukung penggunaan komersial (lisensi MIT, Apache-2.0, atau BSD).
3. **Arsitektur Extensible (Pola Adapter):**
   * Mesin AI dibungkus di balik antarmuka abstrak (`BaseTTSAdapter`, `BaseImageAdapter`, `BaseVideoAdapter`) sehingga pergantian model AI di masa depan tidak memerlukan perubahan pada kode API maupun Frontend.

---

## 5. Metrik Keberhasilan MVP (KPI)

* **Akurasi Pelafalan Bahasa Indonesia:** > 95% kata dalam naskah uji (termasuk angka dan istilah umum) dilafalkan tanpa kesalahan fatal setelah melewati modul normalisasi & leksikon.
* **Efisiensi Revisi Naskah:** Waktu *re-render* untuk revisi 1 blok kalimat < 5 detik pada GPU lokal.
* **Kepatuhan Standar Audio:** Output akhir terukur stabil di **-14.0 LUFS (± 0.5 LU)** tanpa distorsi *clipping*.
