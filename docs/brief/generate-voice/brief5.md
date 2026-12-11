# Brief 5: Worker TTS + antrean Redis (dengan MockAdapter tanpa GPU)

- **Modul**: generate-voice
- **Status**: Selesai
- **Bergantung pada**: brief1
- **Estimasi**: 4–6 jam

## 1. Tujuan
Ada worker yang mengambil job dari `queue:audio` di Redis, memanggil `BaseTTSAdapter`, dan menulis hasil WAV + status job. Untuk pengembangan dan CI dibuat `MockTTSAdapter` (menghasilkan nada sintetis) sehingga **tidak butuh GPU atau model**. Adapter asli (GPT-SoVITS) dikerjakan di brief8.

## 2. Konteks yang wajib dibaca
- `docs/02-SYSTEM-ARCHITECTURE.md` bagian 3 dan 4
- `docs/01-PRD-Multimodal-Studio.md` NFR 1 dan 3
- `starter-repo/workers/tts-engine/adapters/base_tts.py`

## 3. File yang dibuat / diubah
(Path relatif ke `starter-repo/workers/tts-engine/`.)

| Aksi | Path |
|------|------|
| Buat | `adapters/mock_tts.py` |
| Buat | `adapters/registry.py` |
| Buat | `worker.py` |
| Buat | `job_protocol.py` |
| Buat | `requirements.txt` (`redis`, `numpy`, `soundfile`) |
| Buat | `requirements-dev.txt` (`-r requirements.txt`, `pytest`, `fakeredis`) |
| Buat | `tests/test_mock_adapter.py`, `tests/test_worker.py` |

**Jangan sentuh**: `adapters/base_tts.py` (kontrak tetap), `services/api-gateway/*`.

## 4. Spesifikasi

### 4.1 Protokol job (`job_protocol.py`) — kontrak dengan API Gateway
Dokumentasikan dan implementasikan konstanta + helper:

- Antrean: Redis **list** `queue:audio`. Producer `LPUSH`, worker `BRPOP` (timeout 5 s agar bisa berhenti bersih).
- Payload job (JSON string):
  ```json
  {
    "job_id": "uuid",
    "type": "synthesize_block",
    "engine_type": "gpt_sovits",
    "text": "teks ternormalisasi",
    "reference_audio_path": "voice_samples/abc.wav",
    "reference_text": "transkrip referensi",
    "embedding_path": null,
    "speed": 1.0,
    "seed": 42,
    "output_wav_path": "assets/audio/blk_ab12cd34ef56.wav"
  }
  ```
  **Semua path relatif terhadap `STORAGE_DIR`** (env `STORAGE_DIR`, harus sama dengan milik API; di Docker mount ke folder yang sama). Worker me-resolve path dan **menolak** (status `failed`, error `"path di luar STORAGE_DIR"`) path yang keluar dari `STORAGE_DIR`. Adapter menerima path absolut hasil resolve (kontrak `BaseTTSAdapter` tidak berubah).
- Status job: Redis **hash** `job:{job_id}` dengan field `status` (`queued|running|done|failed`), `duration_ms`, `error`, `updated_at` (epoch). TTL 24 jam.
- Producer (API) menulis `status=queued` saat enqueue; worker mengubah ke `running` → `done`/`failed`.

### 4.2 `MockTTSAdapter(BaseTTSAdapter)`
- `load_model()` no-op.
- `extract_speaker_embedding()` menulis file `.npy` kecil (vektor acak dengan seed tetap) dan mengembalikan path-nya.
- `synthesize()` menulis WAV mono 24 kHz berisi sinus; durasi = `max(0.4, jumlah_kata × 0.35 / speed)` detik. Hasil **deterministik** untuk input sama (frekuensi diturunkan dari hash teks). Mengembalikan `output_wav_path`; membuat folder induk bila belum ada.

### 4.3 `registry.py`
`get_adapter(engine_type: str) -> BaseTTSAdapter`. Env `TTS_BACKEND=mock|real` (default `mock`). Pada `mock`, semua `engine_type` memakai `MockTTSAdapter`. Pada `real` untuk saat ini `raise NotImplementedError("Dikerjakan di brief8")`. Adapter dibuat **sekali** per `engine_type` dan di-cache (model tetap hangat).

### 4.4 `worker.py`
- Loop: `BRPOP` → parse → set `running` → `adapter.synthesize(...)` → hitung `duration_ms` dari file hasil (`soundfile.info`) → set `done`.
- Exception apa pun saat memproses satu job → `status=failed`, `error=str(exc)`; worker **tidak boleh mati**.
- JSON rusak → log dan lewati.
- Setelah tiap job: jika `torch` terpasang, panggil `torch.cuda.empty_cache()` (bungkus try/except ImportError; jangan jadikan `torch` dependensi wajib).
- Job diproses **berurutan** satu per satu (QA-07).
- Konfigurasi via env: `REDIS_URL`, `QUEUE_AUDIO`, `STORAGE_DIR` (default sesuai `.env.example`).
- Fungsi `process_one(redis_client, adapter_provider, timeout=5) -> bool` dipisah dari `main()` agar mudah dites; `main()` hanya loop + handle `KeyboardInterrupt`.

## 5. Langkah pengerjaan
1. `job_protocol.py` → `MockTTSAdapter` + test → registry → `process_one` + test dengan `fakeredis` → `main()`.
2. Uji manual dengan Redis asli: `docker compose up redis`, `LPUSH` satu job lewat skrip kecil, jalankan worker, cek file WAV muncul.

## 6. Kriteria selesai
- [ ] `pytest -q` lulus dengan test: mock menghasilkan WAV valid 24 kHz; durasi memanjang bila teks panjang & memendek bila speed naik; output deterministik; worker memproses 3 job berurutan dan statusnya `done`; job dengan `reference_audio_path` tak valid pada adapter yang di-patch melempar error → `failed` dan job berikutnya tetap diproses; JSON rusak tidak membuat worker crash; path `../../etc/x` ditolak.
- [ ] Tidak ada import `torch` tingkat atas.

## 7. Di luar cakupan
- Integrasi dengan API (brief6), adapter GPT-SoVITS (brief8), retry otomatis.

## 8. Catatan untuk pengerja
- Folder `tts-engine` berjalan sebagai proses Python **terpisah** dari API Gateway; jangan impor kode dari `services/api-gateway`.
- `adapters/` sudah punya `__init__.py`; pastikan test bisa mengimpor `adapters.*` (tambahkan `pytest.ini` dengan `pythonpath = .`).

## Temuan pengerja
Dikerjakan 2026-12-09. `pytest -q` di `workers/tts-engine` → **27 passed, 1 skipped** (tanpa Redis asli) dan **28 passed** dengan `REDIS_TEST_URL` diset. Test dijalankan memakai venv `services/api-gateway` (paket yang dibutuhkan beririsan: `redis`, `numpy`, `soundfile`, `pytest`, `fakeredis`); worker belum punya venv sendiri.

**Uji manual dengan Redis asli** (Redis Laragon 5.0.14 di port 6390, bukan 6379; dihentikan setelahnya): 4 job di-`LPUSH`, worker memproses berurutan → 3 `done` (durasi 1050/2800/400 ms), 1 job dengan `output_wav_path: ../../luar.wav` → `failed: path di luar STORAGE_DIR` dan tidak ada file di luar storage. Setelah worker menganggur 14 detik, job yang datang belakangan tetap diproses.

**Bug penting yang hanya muncul di Redis asli (fakeredis tidak menangkapnya):** pada redis-py 8.2.0, `BRPOP timeout=5` di antrean kosong melempar `TimeoutError` tepat di detik ke-5 (batas baca socket default sama dengan timeout BRPOP; klien kalah berlomba), dan worker mati. Risikonya bukan hanya worker mati: job yang tiba tepat di saat itu bisa hilang. Diverifikasi: konfigurasi default gagal 2/2, `socket_timeout=30` berhasil 2/2. Perbaikan di `worker.py`:
- `make_redis_client()` memakai `socket_timeout = timeout BRPOP + 30 s` dan `protocol=2` (juga menghilangkan peringatan RESP3 pada Redis lama).
- `run_loop()` menangkap `redis.exceptions.RedisError`, mencatat, jeda 2 detik, lalu lanjut (worker tidak mati bila Redis sempat putus).
- Test regresi: `test_real_redis_idle_brpop_does_not_raise` (dilewati kecuali `REDIS_TEST_URL` diset), plus test klien dan test loop yang bertahan dari `ConnectionError`.
- **Implikasi untuk brief6**: klien Redis di API Gateway yang melakukan `LPUSH` dan membaca status tidak memakai BRPOP, jadi tidak terkena bug ini; tetapi bila API memakai redis-py dengan perintah blocking, atur `socket_timeout` eksplisit.

Keputusan implementasi:
- `process_one` mengembalikan `True` bila ada item yang diambil (berhasil, gagal, maupun dibuang karena rusak) dan `False` bila timeout. Item dengan JSON rusak atau field hilang dibuang dan dicatat di log (tanpa `job_id` yang valid, status tidak bisa ditulis).
- `torch.cuda.empty_cache()` hanya dipanggil bila `torch` **sudah ada di `sys.modules`** (dimuat adapter); worker tidak mengimpor `torch` hanya untuk mengosongkan cache. Ada test AST yang memastikan tidak ada `import torch` tingkat atas.
- `enqueue_job()` di `job_protocol.py` adalah helper producer untuk test/skrip; API Gateway tidak boleh mengimpor dari folder worker (brief6 menerapkan protokol yang sama di sisinya).
- Mock: `extract_speaker_embedding` menulis `.npy` deterministik (seed tetap); `synthesize` menulis sinus 24 kHz PCM_16 dengan fade 10 ms.

Temuan di luar cakupan (tidak diperbaiki):
- Tidak ada retry otomatis: job yang gagal di tengah (mis. Redis putus setelah job diambil) hilang dan harus di-enqueue ulang oleh API (sesuai "di luar cakupan"; brief6 sebaiknya memeriksa status `queued` yang terlalu lama).
- Job yang sedang berjalan saat worker dimatikan tidak ditandai `failed`; tertahan di `running` sampai TTL 24 jam habis.
- Hanya satu worker yang didukung (tidak ada penguncian antar-worker); QA-07 aman karena satu proses memproses satu job.
