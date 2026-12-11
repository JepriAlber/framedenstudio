# Brief 7: Auto-Mastering DSP, SRT akurat, dan Export Master

- **Modul**: generate-voice
- **Status**: Review (verifikasi `ffmpeg ebur128` / `ffprobe` belum dijalankan: ffmpeg tidak terpasang)
- **Bergantung pada**: brief6 (untuk endpoint); bagian DSP/SRT (4.1–4.2) bisa dikerjakan setelah brief1
- **Estimasi**: 6–8 jam

## 1. Tujuan
Menggabungkan audio blok aktif menjadi master `.wav` (24-bit) + `.mp3` (320 kbps) + `.srt`, terukur di **-14.0 LUFS ± 0.5**, peak ≤ -1.0 dBTP, dan timestamp SRT akurat < 50 ms (QA-05, QA-06).

## 2. Konteks yang wajib dibaca
- `docs/01-PRD-Multimodal-Studio.md` FR-1.4 dan FR-1.5
- `docs/04-ROADMAP-AND-QA-CHECKLIST.md` QA-05, QA-06
- `app/core/audio_dsp.py` (kode awal; **ada kekurangan**, lihat 4.1)

## 3. File yang dibuat / diubah
(Path relatif ke `starter-repo/services/api-gateway/`.)

| Aksi | Path |
|------|------|
| Ubah | `app/core/audio_dsp.py` |
| Buat | `app/core/srt.py` |
| Buat | `app/core/export_service.py` |
| Buat | `app/api/export.py` |
| Ubah | `app/main.py`, `app/schemas.py` |
| Buat | `tests/test_audio_dsp.py`, `tests/test_srt.py`, `tests/test_export_api.py` |

## 4. Spesifikasi

### 4.1 Perbaikan `audio_dsp.py`
Masalah pada kode awal:
1. **Timestamp SRT salah**: `combined.append(seg, crossfade=...)` menumpuk segmen `crossfade_ms` ke belakang, sehingga `start_ms` yang dicatat sebelum append meleset. Perbaikan yang diwajibkan (agar timeline pasti): **ganti crossfade-tumpang-tindih dengan fade pendek**. Untuk tiap segmen terapkan `seg.fade_in(crossfade_ms).fade_out(crossfade_ms)` lalu sambung biasa (`+=`), tanpa tumpang-tindih. Dengan begitu `start_ms` = panjang `combined` sebelum segmen ditambahkan, `end_ms = start_ms + len(seg)`, jeda tidak masuk ke SRT, dan total durasi = jumlah durasi segmen + jeda. Parameter `crossfade_ms` tetap dipakai sebagai panjang fade (0 = tanpa fade). Catat di Temuan bahwa implementasi "crossfade" di PRD FR-1.4 diwujudkan sebagai micro-fade (hasil akustik setara untuk menghilangkan klik).
2. **Urutan DSP**: PRD mensyaratkan High-Pass 80 Hz → denoise/noise-gate ringan → EQ+Compressor 3:1 → normalisasi LUFS → limiter. Kode awal menaruh `Gain(+2 dB)` dan `Limiter` **sebelum** normalisasi, lalu peak di-scale manual. Susun ulang: `HighpassFilter` → `NoiseGate(threshold -50 dB)` → `Compressor(3:1)` → (EQ ringan opsional: `HighShelfFilter` +1.5 dB @ 6 kHz) → normalisasi LUFS → `Limiter(-1.0 dB)`. Setelah limiter, **ukur ulang** loudness; jika di luar ±0.5 LU dari target, lakukan satu iterasi koreksi lalu limiter lagi.
3. Hapus file `.raw.wav` sementara di blok `finally` (sekarang bocor bila exception).
4. Segmen yang durasinya < 2× `crossfade_ms` dilewati dari fade (hindari memangkas ucapan sangat pendek).
5. Parameter `target_lufs` dan `sample_rate` tetap di konstruktor. Jika `block_items` kosong → `ValueError("Tidak ada blok audio.")`.

Tanda tangan publik `assemble_and_master(block_items, output_wav_path, output_srt_path, crossfade_ms=15) -> (wav, srt, total_ms)` **dipertahankan**. Tambahkan field opsional `mp3_path: Optional[Path] = None`; bila diisi, ekspor MP3 320 kbps via `pydub`/ffmpeg.

### 4.2 `srt.py`
Pisahkan pembentuk SRT dari DSP:
```python
def build_srt(entries: list[dict]) -> str   # entries: {start_ms, end_ms, text}
def format_timestamp(ms: int) -> str        # 00:00:01,250
```
Aturan: nomor mulai 1, baris kosong antar entri, teks pakai `raw_text` (bukan teks ternormalisasi), UTF-8. `end_ms` ≥ `start_ms`; entri yang `end < start` dibetulkan menjadi `end = start`.

### 4.3 Endpoint
`POST /api/v1/projects/{project_id}/export-master` body `{"formats": ["wav","mp3"], "crossfade_ms": 15}`:
1. Ambil blok terurut. Jika ada blok tanpa audio **terbaru** (hash aset ≠ hash blok) → 409 `{"detail": "...", "missing_block_ids": [...]}`.
2. Jalankan mastering (sinkron cukup untuk MVP; jalankan di `run_in_threadpool` agar event loop tidak terblokir).
3. Simpan di `STORAGE_DIR/exports/{project_id}/master_{timestamp}.{wav,mp3,srt}` (di DB: path relatif; audio blok dibaca lewat `resolve_storage_path`); buat `MediaAsset(asset_type="master_export")` per file dengan `metadata_json` berisi `lufs`, `true_peak_db`, `total_duration_ms`.
4. Respons: id aset + `lufs` + `true_peak_db` + `duration_ms` (tanpa path absolut).
- `GET /api/v1/assets/{asset_id}/download` — `FileResponse`, 404 jika tidak ada. Pastikan path berasal dari DB, bukan dari input klien (cegah path traversal).

## 5. Langkah pengerjaan
1. Test DSP dengan audio sintetis (sinus 2–3 blok) **sebelum** mengubah kode; lihat gagal; perbaiki.
2. `srt.py` + test.
3. Service + endpoint + test dengan blok audio mock.
4. Verifikasi independen dengan ffmpeg: `ffmpeg -i master.wav -af ebur128=peak=true -f null -` dan catat hasilnya di Temuan.

## 6. Kriteria selesai
- [ ] `pytest -q` lulus dengan test: master dari 10 sinus berbeda amplitudo → LUFS ∈ [-14.5, -13.5] dan peak ≤ -1.0 dBFS; timestamp SRT blok ke-n sama dengan posisi sebenarnya (toleransi < 50 ms) **dengan dan tanpa** fade, dan `total_duration_ms` = jumlah durasi + jeda; blok kosong → `ValueError`; file sementara terhapus saat error; export dengan blok belum dirender → 409.
- [ ] Hasil `ebur128` ffmpeg pada file keluaran ada di Temuan (Integrated ≈ -14, True Peak ≤ -1.0).
- [ ] MP3 terbentuk dan bisa dibuka (`ffprobe` bitrate ≈ 320k).

## 7. Di luar cakupan
- Denoise berbasis ML, EQ lanjutan, ekspor video, BGM/ducking.

## 8. Catatan untuk pengerja
- `pedalboard.NoiseGate` dan `HighShelfFilter` ada di versi ≥ 0.9; jika tidak tersedia, catat versi dan tanyakan.
- Audio mono 44.1 kHz sudah cukup; jangan ubah sample rate default.
- `True Peak` ≠ sample peak. Jika tidak ada pustaka true-peak, upsample 4× lalu ukur peak (`scipy.signal.resample_poly`), dan catat metodenya.

## Temuan pengerja
Dikerjakan 2026-12-09. `pytest -q` → **146 passed, 1 skipped** (35 test baru untuk brief ini; yang dilewati = verifikasi `ffmpeg ebur128`, lihat di bawah). Test DSP ditulis lebih dulu dan dijalankan terhadap kode lama: 9 gagal (bug terbukti), lalu lulus setelah penulisan ulang.

### Yang BELUM terpenuhi (menunggu keputusan)
- **Verifikasi independen `ffmpeg ebur128` dan `ffprobe` tidak bisa dijalankan**: ffmpeg tidak terpasang di mesin ini dan pemasangan binary lewat `pip install imageio-ffmpeg` ditolak oleh pemeriksa izin, jadi tidak dipaksakan. Sebagai gantinya, loudness dan true peak diukur ulang dari **file hasil unduhan** memakai `pyloudnorm` (implementasi ITU-R BS.1770 terpisah dari kode produksi) dan true peak via oversampling 4x; bitrate MP3 dihitung dari ukuran file ÷ durasi. Test `test_ffmpeg_ebur128_agrees` sudah ditulis dan akan jalan otomatis begitu `ffmpeg` ada di PATH (atau env `FFMPEG_BINARY` diisi). **Untuk menutup brief ini**: pasang ffmpeg, jalankan `pytest tests/test_audio_dsp.py -k ffmpeg`, lalu salin hasil `I:` dan `Peak:` ke sini.

### Hasil terukur
- **E2E nyata** (Redis 6390 + API 8001 + worker mock; semua dihentikan setelahnya): export sebelum render → 409 (4 blok hilang); setelah `synthesize-all` → `export-master`: **-14.00 LUFS**, true peak -9.08 dBTP (sinus mock berkrest rendah), 12 900 ms, WAV PCM_24 44.1 kHz, **MP3 321 kbps** dengan durasi sama, SRT konsisten dengan jeda (blok 1 berakhir 1750 ms, blok 2 mulai 2100 ms = +350 ms jeda). Tanpa error di log API maupun worker.
- Materi mirip ucapan (crest factor tinggi, dengan/tanpa puncak plosif 0.7) juga mendarat di [-14.5, -13.5] LUFS dengan true peak ≤ -1.0 dBTP.

### Bug di kode starter yang diperbaiki
1. **Timestamp SRT meleset** saat crossfade (crossfade menumpuk segmen ke belakang). Diganti fade-in/out 15 ms per blok + sambung biasa; start/end = posisi sampel sebenarnya. (PRD FR-1.4 "micro-crossfade" diwujudkan sebagai micro-fade; efek akustik menghilangkan klik setara. Ada test yang membuktikan lompatan sampel di sambungan lebih kecil dengan fade.)
2. **`pedalboard.Limiter` bukan limiter berambang tetap** (pedalboard 0.9.26): ia menambah gain ≈ `-threshold + 3.7 dB` dan langit-langitnya di 0 dBFS, bukan di `threshold`. Terbukti: sinus -26 dBpk → -21.3 dBpk (thr -1) dan -16.3 (thr -6). Kode starter memakainya dengan asumsi keliru, dan versi pertama penulisan ulang saya membuat master -9.85 LUFS sebelum penyebabnya ketemu. Diganti `limit_true_peak()` (look-ahead offline berbasis inter-sample peak, filter minimum + rata-rata bergerak 20 ms) yang hanya mengurangi gain dan tidak menyentuh audio di bawah langit-langit.
3. **Koreksi loudness iteratif** pada sinyal sebelum limiter (maks 5 iterasi, berhenti bila ≤ 0.1 LU dari target) karena limiter menurunkan loudness pada materi peaky.
4. **Pengaman true peak** akhir ke -1.02 dBTP (margin 0.02 dB untuk kuantisasi PCM_24); diukur dengan oversampling 4x **per potongan 10 detik** agar audio panjang tidak menghabiskan memori.
5. **File SRT berbeda per OS**: `Path.write_text` di Windows mengubah `\n` menjadi `\r\n`. Ditemukan oleh test API (bukan test DSP). Sekarang ditulis sebagai byte (LF, UTF-8) di semua OS; ada test `b"\r" not in srt`.
6. **Tanpa file sementara**: perakitan kini sepenuhnya di memori (tidak ada `.raw.wav` yang bisa bocor). Bila penulisan keluaran gagal di tengah, file yang sudah tertulis dihapus.
7. Audio hening → `ValueError("Audio hening: ...")` (422 di API); audio < 0.4 s (di bawah blok pengukur LUFS) tidak crash, `lufs` = `null`; item kosong → `ValueError("Tidak ada blok audio.")`.

### Keputusan implementasi
- **MP3 lewat `soundfile`/libsndfile 1.2.2** (`format="MP3"`, CBR, `compression_level=0.0` → ±320 kbps), **bukan pydub/ffmpeg** seperti rancangan brief. Alasan: tidak butuh ffmpeg di mesin pengembang, dan lepas dari `audioop` yang dihapus di Python 3.13 (dependensi `pydub`). Syarat: libsndfile ≥ 1.1 (paket `libsndfile1` di image Debian Bookworm = 1.2.x; Dockerfile sudah memasangnya). `pydub` kini tidak dipakai lagi tetapi dibiarkan di `requirements.txt` (bisa dihapus kemudian).
- Pembacaan blok memakai `soundfile` (PCM 16/24/32 dan float), downmix ke mono, resample `scipy.signal.resample_poly`; campuran sample rate / stereo / bit-depth diuji.
- Urutan DSP: HPF 80 Hz → NoiseGate -50 dB → Compressor 3:1 → HighShelf +1.5 dB @ 6 kHz → normalisasi LUFS → limiter true-peak. Target LUFS dari env `TARGET_LUFS` (default -14.0) lewat `config.py`.
- `export-master` ditulis sebagai `def` biasa (bukan `async def`) sehingga FastAPI menjalankannya di threadpool dan mastering berat tidak memblokir event loop; ini memenuhi tujuan `run_in_threadpool` dengan kode lebih sederhana.
- WAV selalu dirender sebagai perantara; bila `formats` tidak memuat `"wav"`, file itu dihapus dan tidak dicatat. SRT selalu dibuat. Setiap file dicatat sebagai `MediaAsset(asset_type="master_export")` dengan `lufs`, `true_peak_db`, `total_duration_ms`.
- Respons 409: `{"detail": "...", "missing_block_ids": [...]}`; blok dianggap tidak siap bila hash aset ≠ hash blok terkini (diuji untuk edit teks dan ubah speed). Respons tidak memuat path absolut; unduhan memakai path dari DB lewat `resolve_storage_path` (traversal `../` → 404, diuji).

Temuan di luar cakupan (tidak diperbaiki):
- Limiter bukan true-peak limiter bersertifikat; jaminan akhirnya adalah pengaman gain global. Untuk materi sangat peaky hasil bisa sedikit di bawah target; tidak ada kasus uji yang gagal.
- `NoiseGate -50 dB` bisa memotong ekor ucapan yang sangat pelan; perlu didengar pada suara asli (brief8), bukan hanya diukur.
- Export berjalan sinkron di satu request; proyek berdurasi puluhan menit akan membuat request lama (belum ada job/progress untuk export).
- File export lama tidak pernah dibersihkan (tiap export membuat set file baru di `exports/{project_id}/`).
- Dua warning tersisa di pytest: `datetime.utcnow` (database.py) dan `httpx` deprecated di `starlette.testclient`.
