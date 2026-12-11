# Brief — Tugas untuk Developer Junior / AI Agent

Folder ini berisi **brief**: dokumen tugas kecil, mandiri, dan siap dikerjakan oleh developer junior atau AI agent murah. Brief ditulis oleh arsitek/lead (berdasarkan PRD & arsitektur di `docs/01`–`04`).

## Struktur

```text
docs/brief/
├── README.md              # Aturan & indeks (file ini)
├── _TEMPLATE.md           # Template brief — salin untuk membuat brief baru
└── <modul>/               # Satu folder per modul, mis. generate-voice/
    ├── brief1.md
    ├── brief2.md
    └── ...
```

Penomoran `briefN.md` berurutan **per modul**. Urutan = urutan pengerjaan, kecuali brief menyebut dependensi lain.

## Aturan penulisan brief

1. **Satu brief = satu hasil yang bisa diverifikasi** (idealnya selesai < 1 hari).
2. **Mandiri**: pengerjanya tidak perlu menebak. Sebutkan file yang dibaca, file yang dibuat/diubah, dan file yang **tidak boleh** disentuh.
3. **Kontrak jelas**: tanda tangan fungsi / endpoint / skema yang harus dipenuhi ditulis eksplisit.
4. **Kriteria selesai terukur**: perintah test yang harus lulus, atau output yang harus dihasilkan.
5. **Di luar cakupan** ditulis tegas agar agent tidak melebar.

## Konvensi bersama (berlaku untuk semua brief)

- Path di database dan antar-service **relatif terhadap `STORAGE_DIR`**; hanya server yang me-resolve ke path absolut, lewat `resolve_storage_path` (dibuat di brief1). Path absolut tidak pernah dikirim ke klien.
- Pesan error untuk pengguna berbahasa Indonesia; nama kode/identifier berbahasa Inggris.
- Hanya API Gateway yang menulis ke database; worker hanya menulis file dan status di Redis.
- Setiap brief wajib menyertakan test otomatis; jangan menandai selesai sebelum `pytest -q` hijau.
- Temuan di luar cakupan dicatat di bagian "Temuan pengerja", tidak diperbaiki diam-diam.

## Alur kerja

`Draft` → `Siap` → `Dikerjakan` → `Review` → `Selesai`

Status dicatat di bagian atas tiap brief dan di indeks di bawah.

## Indeks brief

| Modul | Brief | Judul | Status | Bergantung pada |
|-------|-------|-------|--------|-----------------|
| generate-voice | [brief1](generate-voice/brief1.md) | Stabilkan fondasi starter-repo + test harness | Selesai* | — |
| generate-voice | [brief2](generate-voice/brief2.md) | Script parser, kamus pelafalan, hash cache | Selesai | 1 |
| generate-voice | [brief3](generate-voice/brief3.md) | API Project & Scene Block | Selesai | 1, 2 |
| generate-voice | [brief4](generate-voice/brief4.md) | Voice Vault (unggah & validasi sampel) | Selesai | 1 |
| generate-voice | [brief5](generate-voice/brief5.md) | Worker TTS + Redis + MockAdapter | Selesai | 1 |
| generate-voice | [brief6](generate-voice/brief6.md) | Sintesis blok + Smart Hash Caching | Selesai | 3, 4, 5 |
| generate-voice | [brief7](generate-voice/brief7.md) | Auto-Mastering DSP, SRT, Export Master | Review** | 6 (DSP/SRT: 1) |
| generate-voice | [brief8](generate-voice/brief8.md) | Adapter GPT-SoVITS asli (butuh GPU, senior) | Review*** | 5 |

\* brief1: `docker build` belum diverifikasi (Docker tidak terpasang di mesin pengembang).

\*\* brief7: semua test dan E2E lulus (diukur ulang dengan `pyloudnorm`), tetapi verifikasi independen dengan `ffmpeg ebur128` / `ffprobe` belum dijalankan karena ffmpeg tidak terpasang. Lihat bagian "Temuan" di brief7 untuk cara menutupnya.

\*\*\* brief8: adapter selesai dan diuji terhadap server tiruan; **suara asli belum teruji** (mesin tanpa GPU). **GPT-SoVITS tidak mendukung Bahasa Indonesia secara resmi** (kode `id` ditolak); adapter memakai `text_lang="en"` sebagai pendekatan yang belum terbukti. Lihat brief8 bagian "Temuan" untuk keputusan yang dibutuhkan.

**Urutan paralel yang aman**: setelah brief1 selesai, brief2, brief4, dan brief5 bisa dikerjakan bersamaan oleh pengerja berbeda (tidak ada file yang sama). Brief3 menunggu brief2; brief6 menunggu 3, 4, dan 5.
