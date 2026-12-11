# Brief 4: Voice Vault (unggah & validasi sampel suara)

- **Modul**: generate-voice
- **Status**: Selesai
- **Bergantung pada**: brief1
- **Estimasi**: 3–4 jam

## 1. Tujuan
Pengguna dapat mengunggah sampel `.wav` + transkrip untuk membuat profil suara, dan melihat daftarnya. Sampel yang tidak layak ditolak dengan pesan jelas (QA-01).

## 2. Konteks yang wajib dibaca
- `docs/01-PRD-Multimodal-Studio.md` FR-1.1
- `docs/03-DATABASE-AND-API-SPEC.md` (tabel `voice_profiles`, endpoint Voice Vault)
- `docs/04-ROADMAP-AND-QA-CHECKLIST.md` QA-01

## 3. File yang dibuat / diubah
(Path relatif ke `starter-repo/services/api-gateway/`.)

| Aksi | Path |
|------|------|
| Buat | `app/core/audio_validation.py` |
| Buat | `app/api/voices.py` |
| Ubah | `app/schemas.py` (tambah skema voice; jika brief3 belum selesai, buat file ini) |
| Ubah | `app/main.py` (hanya `include_router`) |
| Buat | `tests/test_voices_api.py` |

## 4. Spesifikasi

### 4.1 `audio_validation.py`
```python
class SampleValidationError(ValueError): ...

def validate_reference_sample(path: Path) -> dict:
    """Mengembalikan {duration_s, sample_rate, channels}. Raise SampleValidationError."""
```
Aturan (pakai `soundfile.info`, bukan ekstensi nama file):
- gagal dibaca, atau `info.format != "WAV"` → `"File bukan audio WAV yang valid."`
- `info.subtype` bukan salah satu `PCM_16`, `PCM_24`, `PCM_32`, `FLOAT` → `"Format bit-depth tidak didukung (minimal 16-bit)."`
- durasi < 3 s → `"Durasi sampel terlalu pendek (minimal 3 detik)."`
- durasi > 30 s → `"Durasi sampel terlalu panjang (maksimal 30 detik)."`
- sample rate < 24000 Hz → `"Sample rate terlalu rendah (minimal 24000 Hz)."` (PRD FR-1.1: 24 kHz / 44.1 kHz)
- channel > 2 → `"Maksimal 2 channel (mono/stereo)."`

### 4.2 Endpoint
- `POST /api/v1/voices` — `multipart/form-data`: `name` (wajib), `reference_text` (wajib, tidak kosong), `engine_type` (default `gpt_sovits`, hanya `gpt_sovits|openvoice`), `default_speed` (default 1.0, 0.75–1.5), `file` (wajib).
  - Simpan ke `STORAGE_DIR/voice_samples/{voice_id}.wav` (nama file **dibuat server**, abaikan nama dari klien). Kolom `reference_audio_path` diisi path **relatif** `voice_samples/{voice_id}.wav` (konvensi brief1).
  - Urutan: tulis ke file sementara → validasi → pindah ke lokasi final → insert DB. Jika validasi gagal, **tidak ada** file/baris yang tertinggal. Status 422 + pesan validasi.
  - Batas ukuran unggahan 50 MB → 413.
  - 201 + `{id, name, engine_type, reference_text, default_speed, duration_s, created_at}`. **Jangan** mengembalikan path file internal.
- `GET /api/v1/voices` — daftar profil, terbaru dulu.
- `DELETE /api/v1/voices/{id}` — hapus baris + file; 404 jika tidak ada; 409 jika masih dipakai `projects.default_voice_id` atau `scene_blocks.voice_profile_id`.

### 4.3 Embedding
Ekstraksi embedding dikerjakan worker (brief5/8). Di sini biarkan `embedding_path = NULL`.

## 5. Langkah pengerjaan
1. Fungsi validasi + test unit-nya (buat WAV uji dengan `soundfile`/numpy di test, jangan commit file audio).
2. Endpoint → test API.

## 6. Kriteria selesai
- [ ] `pytest -q` lulus dengan test: WAV valid 5 s diterima; 1 s ditolak; sample rate 16 kHz ditolak; file teks bernama `.wav` ditolak; `reference_text` kosong → 422; hapus profil terpakai → 409; gagal validasi tidak meninggalkan file di `voice_samples/`.
- [ ] Respons tidak mengandung `reference_audio_path`.

## 7. Di luar cakupan
- Preset gaya bicara per suara (fase berikutnya).
- Denoise/otomatis memotong hening.
- Ekstraksi embedding.

## 8. Catatan untuk pengerja
- Sampel pribadi pengguna bersifat sensitif: jangan log isi/path lengkap ke console.
- WAV uji: sinus 440 Hz 24 kHz sudah cukup untuk test.

## Temuan pengerja
Dikerjakan 2026-12-09. `pytest -q` → 83 passed (25 test baru). Juga diuji langsung lewat `curl` ke server sungguhan: unggah WAV 5 s → 201 dengan `duration_s: 5.0`; WAV 1 s → 422 "Durasi sampel terlalu pendek (minimal 3 detik)."; `voice_samples/` hanya berisi file valid. Data uji dihapus setelahnya.

Keputusan implementasi:
- Unggahan dibaca per 1 MB ke file sementara `voice_samples/.upload_<id>.tmp` (batas 50 MB dicek saat membaca, bukan setelah semuanya masuk memori), divalidasi, baru dipindah ke `voice_samples/<id>.wav`. Blok `finally` selalu menghapus file sementara; bila insert DB gagal, file final juga dihapus.
- Validasi form (nama, transkrip, `engine_type`, `default_speed`) dilakukan **sebelum** file dibaca.
- `duration_s` tidak ada di tabel; dihitung dari file (`soundfile.info`) saat membuat/daftar. Bila file hilang/korup, `duration_s` = `null` dan daftar tetap tampil.
- `reference_audio_path` tersimpan relatif (`voice_samples/<id>.wav`) dan **tidak** pernah ada di respons.
- Tambahan validasi di luar daftar: bit-depth minimal 16-bit, dan format harus WAV (FLAC yang diberi nama `.wav` ditolak).
- Hapus profil: 409 bila dipakai `projects.default_voice_id` atau `scene_blocks.voice_profile_id`.

**Pembaruan (saat brief8)**: engine `gpt_sovits` hanya menerima referensi **3–10 detik** (batas model GPT-SoVITS), jadi unggahan `gpt_sovits` > 10 s kini ditolak 422 ("Untuk engine gpt_sovits durasi sampel maksimal 10 detik (batas model)."); `openvoice` tetap 3–30 s. Ini menyimpang dari PRD FR-1.1 (3–30 s) untuk engine tersebut. Ada 2 test baru.

Temuan di luar cakupan (tidak diperbaiki):
- Belum ada cek bahwa `reference_text` cocok dengan isi audio (butuh ASR); kualitas kloning bergantung pada transkrip yang akurat.
- Tidak ada rate-limit/otentikasi pada unggahan (sesuai cakupan MVP lokal).
- Sampel stereo tidak diubah ke mono; adapter TTS yang harus menanganinya (catat untuk brief5/8).
