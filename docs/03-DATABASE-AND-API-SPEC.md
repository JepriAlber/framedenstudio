# Spesifikasi Database Multimodal & Kontrak API — FrameDen Studio

## 1. Desain Skema Database (Multimodal-Ready)

Struktur database berpusat pada entitas **`SceneBlock`**. Setiap blok merepresentasikan satu unit kalimat/adegan yang menghubungkan teks naskah dengan aset audio, gambar, dan klip video secara sinkron.

### Entity-Relationship Overview
* **`projects`** `1 ──── *` **`scene_blocks`**
* **`voice_profiles`** `1 ──── *` **`scene_blocks`**
* **`scene_blocks`** `1 ──── *` **`media_assets`** (tipe: `audio`, `image`, `video`)

### Definisi Tabel Utama

1. **`projects`**
   * `id` (UUID, PK)
   * `title` (String) — Judul konten/video
   * `aspect_ratio` (String) — `"16:9"`, `"9:16"`, atau `"1:1"`
   * `default_voice_id` (UUID, FK -> `voice_profiles.id`)
   * `style_prompt_prefix` (Text, Nullable) — Prefix gaya visual proyek (untuk Fase 2)
   * `global_seed` (Integer) — Seed visual proyek agar konsisten
   * `created_at`, `updated_at` (Timestamp)

2. **`voice_profiles` (Voice Vault)**
   * `id` (UUID, PK)
   * `name` (String) — Contoh: `"Narasi Santai"`
   * `engine_type` (String) — `"gpt_sovits"` | `"openvoice"`
   * `reference_audio_path` (String) — Path ke file `.wav` bersih
   * `reference_text` (Text) — Transkrip akurat dari sampel audio referensi
   * `embedding_path` (String, Nullable) — Path vektor karakteristik suara yang sudah diekstrak
   * `default_speed` (Float, default `1.0`)
   * `created_at` (Timestamp)

3. **`scene_blocks` (Unit Inti Studio)**
   * `id` (UUID, PK)
   * `project_id` (UUID, FK -> `projects.id`)
   * `order_index` (Integer) — Urutan blok dalam naskah (`0, 1, 2, ...`)
   * `raw_text` (Text) — Teks asli yang ditulis pengguna
   * `normalized_text` (Text) — Teks hasil normalisasi angka/leksikon untuk dibaca TTS
   * `visual_prompt` (Text, Nullable) — Deskripsi gambar/video untuk adegan ini (Fase 2 & 3)
   * `voice_profile_id` (UUID, FK, Nullable) — Override suara khusus blok ini jika berbeda dari proyek
   * `speech_speed` (Float, default `1.0`)
   * `pause_after_ms` (Integer, default `350`) — Jeda hening setelah blok selesai
   * `audio_hash` (String, Index) — SHA-256 untuk *smart caching*
   * `active_audio_id` (UUID, FK -> `media_assets.id`, Nullable)
   * `active_image_id` (UUID, FK -> `media_assets.id`, Nullable)
   * `active_video_id` (UUID, FK -> `media_assets.id`, Nullable)

4. **`media_assets` (Pustaka Aset Terpadu)**
   * `id` (UUID, PK)
   * `project_id` (UUID, FK)
   * `block_id` (UUID, FK, Nullable)
   * `asset_type` (Enum) — `"audio"` | `"image"` | `"video"` | `"master_export"`
   * `file_path` (String)
   * `duration_ms` (Integer, Nullable) — Durasi presisi dalam milidetik (penting untuk `.srt` dan sinkronisasi video)
   * `metadata_json` (JSON) — Menyimpan seed, parameter model, LUFS, dll.
   * `created_at` (Timestamp)

---

## 2. Kontrak Endpoint REST API (FastAPI v1)

### Manajemen Proyek & Naskah
* `POST /api/v1/projects` — Membuat proyek baru.
* `POST /api/v1/projects/{project_id}/parse-script` — Menerima naskah mentah panjang, memecahnya via `script_parser.py`, dan otomatis membuat daftar `scene_blocks`.
* `PATCH /api/v1/blocks/{block_id}` — Mengubah teks, kecepatan bicara, atau jeda pada satu blok spesifik.

### Voice Vault (Profil Suara)
* `POST /api/v1/voices` — Mengunggah sampel suara `.wav` + transkrip untuk membuat profil baru.
* `GET /api/v1/voices` — Menampilkan daftar seluruh profil suara tersimpan.

### Sintesis & Mastering Audio (MVP)
* `POST /api/v1/blocks/{block_id}/synthesize-audio` — Memasukkan tugas render 1 blok ke `queue:audio` (melewati render jika `audio_hash` sudah ada di cache).
* `POST /api/v1/projects/{project_id}/synthesize-all` — Merender seluruh blok yang belum memiliki cache audio terbaru.
* `POST /api/v1/projects/{project_id}/export-master` — Menggabungkan seluruh blok aktif, menjalankan *Auto-Mastering* (-14 LUFS), dan menghasilkan file `.wav`/`.mp3` + `.srt`.

### Ekspansi Visual (Fase 2 & 3)
* `POST /api/v1/blocks/{block_id}/generate-image` — Memasukkan tugas pembuatan gambar ke `queue:image`.
* `POST /api/v1/blocks/{block_id}/generate-video` — Memasukkan tugas *image-to-video* ke `queue:video`.
* `POST /api/v1/projects/{project_id}/render-video` — Merakit seluruh klip video, audio master, dan takarir menjadi `.mp4`.
