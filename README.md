# FrameDen Studio (`framedenstudio`) — Multimodal AI Creative Studio

**FrameDen Studio** (`framedenstudio`) adalah aplikasi studio kreatif berbasis AI modular yang dirancang untuk kreator konten agar dapat memproduksi aset **Audio (Voice Cloning)**, **Gambar (AI Image Generation)**, dan **Video (AI Video & Auto-Assembly)** secara mandiri, bebas sengketa hak cipta suara pihak ketiga, dan aman untuk monetisasi platform.

## Fokus Pengembangan Bertahap
1. **Fase 1 (MVP — Fokus Saat Ini): Modul Audio & Voice Cloning Studio**
   - Manajemen profil suara pribadi (*Voice Vault*).
   - Pemecah naskah cerdas Bahasa Indonesia (*Smart Script Parser* & kamus pelafalan).
   - Generasi suara per blok kalimat dengan *caching* agar revisi cepat.
   - *Auto-Mastering DSP* standar broadcast (**-14 LUFS**) dan ekspor takarir otomatis (`.srt`).
2. **Fase 2: Modul AI Image Generation**
   - Pembuatan ilustrasi/aset visual per blok adegan (*SceneBlock*) dengan penguncian gaya (*Style & Seed Lock*).
3. **Fase 3: Modul AI Video Generation & Editor**
   - Animasi gambar ke video (*Image-to-Video*), sinkronisasi bibir (*Lip-Sync*), penyuntingan *multi-track timeline*, dan perakitan video otomatis via **FFmpeg**.

---

## Struktur Paket Starter Kit

```text
framedenstudio-starter-kit/
├── README.md                                  # Panduan utama & struktur paket
├── docs/
│   ├── 01-PRD-Multimodal-Studio.md            # Product Requirements Document (Lengkap)
│   ├── 02-SYSTEM-ARCHITECTURE.md              # Arsitektur Sistem, Antrean GPU & Pola Adapter
│   ├── 03-DATABASE-AND-API-SPEC.md            # Skema Database Multimodal & Kontrak API FastAPI
│   └── 04-ROADMAP-AND-QA-CHECKLIST.md         # Roadmap 8 Minggu & Checklist Pengujian QA
└── starter-repo/                              # Kerangka Kode Siap Pakai (Monorepo)
    ├── docker-compose.yml                     # Konfigurasi Redis & Service
    ├── .env.example                           # Template variabel lingkungan
    ├── .gitignore                             # Aturan pengecualian Git (weights, storage, env)
    ├── apps/web-studio/README.md              # Panduan setup Frontend Next.js + TypeScript
    ├── services/api-gateway/                  # Backend Orkestrator (Python FastAPI)
    │   ├── requirements.txt
    │   └── app/
    │       ├── main.py                        # Entry point FastAPI
    │       ├── models/database.py             # Skema SQLAlchemy (Project, SceneBlock, MediaAsset)
    │       └── core/
    │           ├── script_parser.py           # Pemecah kalimat & normalisasi angka/singkatan ID
    │           ├── lexicon.json               # Kamus pelafalan istilah teknis & singkatan
    │           └── audio_dsp.py               # Pipeline crossfade, EQ, & normalisasi -14 LUFS
    └── workers/
        ├── tts-engine/adapters/base_tts.py    # Interface Adapter standar untuk GPT-SoVITS/OpenVoice
        ├── image-engine/README.md             # Kontrak integrasi Worker Gambar (Fase 2)
        ├── video-engine/README.md             # Kontrak integrasi Worker Video (Fase 3)
        └── media-composer/README.md         # Kontrak integrasi Perakitan FFmpeg (Fase 3)
```

---

## Langkah Cepat Memulai (Quick Start)

1. Ekstrak file ZIP ini ke folder kerja Anda.
2. Pelajari dokumen **`docs/01-PRD-Multimodal-Studio.md`** dan **`docs/02-SYSTEM-ARCHITECTURE.md`** sebagai acuan pengembangan.
3. Masuk ke folder `starter-repo/services/api-gateway`:
   ```bash
   python -m venv venv
   # Windows: venv\Scripts\activate | Linux/Mac: source venv/bin/activate
   pip install -r requirements.txt
   uvicorn app.main:app --reload --port 8000
   ```
4. Buka `http://localhost:8000/docs` untuk melihat dokumentasi interaktif Swagger API dan menguji endpoint awal (*Script Parser* & *Health Check*).
