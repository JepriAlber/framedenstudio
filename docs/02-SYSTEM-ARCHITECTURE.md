# Dokumen Arsitektur Sistem — FrameDen Studio (`framedenstudio`)

## 1. Filosofi Desain: Multimodal-Ready Modular Monorepo

Aplikasi **FrameDen Studio** dirancang menggunakan pendekatan **Modular Monorepo** dengan pemisahan ketat antara:
1. **Control Plane (Frontend + API Gateway):** Ringan, responsif, menangani interaksi pengguna, pemecahan naskah, database, dan orkestrasi tugas.
2. **Compute Plane (Isolated AI Workers):** Berat, membutuhkan GPU/CPU tinggi, bekerja secara asinkron mengambil tugas dari antrean Redis, dan menyimpan hasil ke *storage* terstruktur.

---

## 2. Diagram Alur Sistem (End-to-End Pipeline)

```text
+-------------------------------------------------------------------+
|                  FRONTEND STUDIO (Next.js / TS)                   |
|  [Voice Vault]   [Script Block Editor]   [Storyboard/Timeline]    |
+---------------------------------+---------------------------------+
                                  | REST API + Server-Sent Events (SSE)
                                  v
+-------------------------------------------------------------------+
|               API GATEWAY & ORCHESTRATOR (FastAPI)                |
|  - Smart Script Parser (ID)    - Pronunciation Lexicon            |
|  - SHA-256 Block Cache Check   - SRT Subtitle Generator           |
+--------+------------------------+------------------------+--------+
         |                        |                        |
         v                        v                        v
  [queue:audio]            [queue:image]            [queue:video]
    (Redis)                  (Redis)                  (Redis)
         |                        |                        |
         v                        v                        v
+-----------------+      +-----------------+      +-----------------+
|   TTS Worker    |      |  Image Worker   |      |  Video Worker   |
| (GPT-SoVITS /   |      | (Flux / SDXL /  |      | (Wan / CogVideo |
| OpenVoice)     |      |  ComfyUI API)   |      |  / Ken Burns)   |
+--------+--------+      +--------+--------+      +--------+--------+
         |                        |                        |
         +------------------------+------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
|              POST-PROCESSING & COMPOSER WORKER                    |
|  - Audio DSP (pedalboard + pyloudnorm -> -14.0 LUFS)              |
|  - Media Composer (FFmpeg: Merge Video + Audio + BGM + SRT)       |
+---------------------------------+---------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
|               STORAGE & DATABASE (SQLite / Postgres)              |
|  /storage/voice_samples   /storage/assets   /storage/exports      |
+-------------------------------------------------------------------+
```

---

## 3. Strategi Isolasi Hardware & Antrean GPU

Model AI untuk suara, gambar, dan video memiliki kebutuhan VRAM dan dependensi versi PyTorch yang berbeda. Menggabungkan semuanya dalam satu proses Python akan menyebabkan konflik *library* dan *CUDA Out-Of-Memory (OOM)*.

| Saluran Antrean | Worker Target | Estimasi VRAM | Strategi Eksekusi |
| :--- | :--- | :--- | :--- |
| `queue:audio` | `tts-engine` | 4 – 6 GB | Berjalan terus-menerus (*warm model*) saat sesi produksi audio agar latensi per blok cepat. |
| `queue:image` | `image-engine` | 8 – 12 GB | Memuat model saat ada antrean; mengaktifkan `enable_model_cpu_offload()` jika VRAM terbatas. |
| `queue:video` | `video-engine` | 12 – 24 GB | Berjalan eksklusif; otomatis mengosongkan VRAM dari worker lain sebelum memulai inferensi video. |
| `queue:compose` | `media-composer` | CPU / NVENC | Berjalan murni menggunakan **FFmpeg** dan **Python DSP** tanpa membebani VRAM model difusi. |

---

## 4. Pola Desain Adapter (Plug-and-Play AI Models)

Ekosistem AI generatif berkembang sangat cepat. Agar **FrameDen Studio** tidak terkunci pada satu model tertentu, setiap worker wajib mengimplementasikan antarmuka abstrak (*Abstract Base Class*):

* **Modul Audio (`BaseTTSAdapter`):**
  * `GPTSoVITSAdapter`: Kualitas kloning suara dan prosodi sangat tinggi, mendukung *fine-tuning* suara pribadi.
  * `OpenVoiceAdapter`: Sangat cepat untuk *zero-shot* dan pemisahan warna suara (*tone color*).
* **Modul Gambar (`BaseImageAdapter`):**
  * `DiffusersAdapter`: Menjalankan model SDXL / Flux langsung via Hugging Face `diffusers`.
  * `ComfyUIHeadlessAdapter`: Mengirimkan grafik alur kerja JSON ke server ComfyUI lokal melalui WebSocket API.
* **Modul Video (`BaseVideoAdapter`):**
  * `KenBurnsMotionAdapter`: Mode ringan berbasis CPU/FFmpeg untuk menganimasikan gambar statis (*zoom/pan* halus) mengikuti durasi audio.
  * `GenerativeVideoAdapter`: Integrasi model *Image-to-Video* (seperti Wan / CogVideoX) untuk klip sinematik.
