# Brief 6: Endpoint sintesis blok + Smart Hash Caching

- **Modul**: generate-voice
- **Status**: Selesai
- **Bergantung pada**: brief3, brief4, brief5
- **Estimasi**: 5–7 jam

## 1. Tujuan
API dapat merender audio satu blok atau seluruh proyek lewat `queue:audio`, dan **melewati render** jika audio dengan `audio_hash` yang sama sudah ada (QA-04: edit 1 dari 20 blok → hanya 1 yang dirender).

## 2. Konteks yang wajib dibaca
- `docs/01-PRD-Multimodal-Studio.md` FR-1.3
- `docs/03-DATABASE-AND-API-SPEC.md` (endpoint "Sintesis & Mastering Audio")
- `docs/04-ROADMAP-AND-QA-CHECKLIST.md` QA-04, QA-07
- `workers/tts-engine/job_protocol.py` (dari brief5) — **kontrak yang harus dipatuhi persis**

## 3. File yang dibuat / diubah
(Path relatif ke `starter-repo/services/api-gateway/`.)

| Aksi | Path |
|------|------|
| Buat | `app/core/queue.py` (klien Redis + enqueue + baca status) |
| Buat | `app/core/synthesis_service.py` |
| Buat | `app/api/synthesis.py` (router) |
| Ubah | `app/main.py` (`include_router`) |
| Ubah | `app/schemas.py` |
| Buat | `tests/test_synthesis_api.py` |

**Jangan sentuh**: kode di `workers/`. Jika protokol kurang, catat di Temuan.

## 4. Spesifikasi

### 4.1 Aturan cache
Cache hit jika ada `MediaAsset(asset_type="audio", block_id=...)` dengan `metadata_json["audio_hash"] == block.audio_hash` **dan** file-nya masih ada di disk. Cache **lintas blok**: boleh memakai ulang aset dari blok lain dalam proyek yang sama dengan hash sama (tulis `copy` baris `MediaAsset` baru yang menunjuk file yang sama, atau set `active_audio_id` ke aset itu — pilih yang paling sederhana dan tulis keputusannya di Temuan).

Cache hit → set `block.active_audio_id`, **tidak** enqueue, respons `{"status": "cached", "asset_id": "..."}`.

### 4.2 Endpoint
- `POST /api/v1/blocks/{block_id}/synthesize-audio`
  - Tentukan voice: `block.voice_profile_id` → `project.default_voice_id`. Tidak ada voice → 422 `"Proyek belum memiliki profil suara."`
  - Cache miss → buat `job_id`, path output **relatif** `assets/audio/{block_id}_{audio_hash[:12]}.wav` (disimpan juga relatif di `MediaAsset.file_path`; `reference_audio_path` diambil apa adanya dari voice), enqueue sesuai protokol, tulis `job:{id}` = `queued`. Respons 202 `{"status":"queued","job_id":"..."}`.
  - Query `?force=true` mengabaikan cache.
- `POST /api/v1/projects/{project_id}/synthesize-all` — jalankan logika yang sama untuk semua blok berurutan; respons `{"cached": n, "queued": m, "jobs": [{"block_id","job_id"}]}`. Blok yang sedang punya job `queued/running` dengan hash sama **tidak** di-enqueue ulang.
- `GET /api/v1/jobs/{job_id}` — baca status dari Redis. Jika `done` dan aset belum tercatat: **finalisasi idempoten** → buat `MediaAsset` (`asset_type="audio"`, `duration_ms`, `metadata_json={"audio_hash","speed","seed","voice_id"}`) dan set `active_audio_id` blok. Memanggil dua kali tidak boleh membuat aset ganda. Job tidak ada → 404.
- `GET /api/v1/projects/{project_id}/synthesis-status` — ringkasan `{"total","ready","queued","failed","missing"}` per blok (`ready` = `active_audio_id` ada dan hash aset == hash blok terkini).

### 4.3 Konfigurasi
`REDIS_URL`, `QUEUE_AUDIO` dari env (nilai default sesuai `.env.example`). `queue.py` harus bisa diganti klien palsu di test (dependency/`get_redis`).

### 4.4 Ketahanan
- Redis mati → 503 `"Antrean tidak tersedia."`, bukan 500.
- **Selalu** panggil `recompute_block` (brief3) sebelum memeriksa cache, agar hash tidak basi (mis. `default_voice_id` proyek baru diganti atau hash `NULL`).

## 5. Langkah pengerjaan
1. `queue.py` + test dengan `fakeredis`.
2. Service (logika cache) + test unit.
3. Router + test API; uji E2E manual: jalankan Redis + worker mock (brief5) + API, sintesis satu proyek, cek file WAV.

## 6. Kriteria selesai
- [ ] `pytest -q` lulus dengan test: miss → job ter-enqueue dengan payload sesuai protokol; setelah job `done` & finalisasi → hit; edit teks 1 dari 5 blok lalu `synthesize-all` → `queued == 1`, `cached == 4` (**QA-04**); ganti speed → miss; `force=true` → enqueue meski hit; finalisasi dua kali → 1 aset; Redis mati → 503.
- [ ] Uji manual E2E berhasil (tulis hasil singkat di Temuan).

## 7. Di luar cakupan
- SSE/WebSocket, retry, pembatalan job, mastering (brief7).

## 8. Catatan untuk pengerja
- Jangan pernah mengembalikan path absolut ke klien.
- Jangan menulis ke DB dari worker; hanya API yang menulis DB.

## Temuan pengerja
Dikerjakan 2026-12-09. `pytest -q` di api-gateway → **105 passed** (22 test baru; fakeredis, worker disimulasikan dengan menulis WAV dan mengubah status job).

**E2E nyata** (Redis Laragon port 6390 + API di port 8001 + worker mock + storage sementara bersama; semua dihentikan setelahnya): upload suara → parse 5 kalimat → `synthesize-all`:
- render pertama: `queued 5, cached 0` → semua job `done` → `synthesis-status`: `ready 5`
- render ulang: `cached 5, queued 0` (tidak ada job baru)
- edit 1 blok lalu `synthesize-all`: `cached 4, queued 1` → **QA-04 terbukti** → `ready 5`. Enam file audio di storage = 5 + 1 hasil edit; tidak ada error di log API maupun worker.

Keputusan implementasi:
- **Cache lintas blok**: `active_audio_id` blok diarahkan ke aset yang sudah ada (tidak membuat baris `MediaAsset` salinan). Konsekuensi: `asset.block_id` menunjuk blok pembuat aset, bukan semua blok pemakainya. Cache hit mensyaratkan aset di proyek yang sama, `audio_hash` sama, dan **file masih ada di disk** (file dihapus → otomatis miss).
- `recompute_block` selalu dipanggil sebelum cek cache; hasilnya di-commit.
- Mencegah enqueue ganda: kunci Redis `synth:{block_id}:{audio_hash}` → `job_id` terakhir. Bila job itu masih `queued/running`, endpoint mengembalikan job yang sama (`status: "running"`, HTTP 202); `synthesize-all` menghitungnya sebagai `in_progress` (field tambahan di luar spesifikasi). `?force=true` mengabaikan cache dan kunci ini.
- `synthesize-all` **merencanakan semua blok dulu** lalu baru enqueue, sehingga bila ada yang tidak valid (mis. belum ada suara) respons 422 dan **tidak ada** job parsial.
- Meta job (`block_id`, `audio_hash`, `output_wav_path`, ...) disimpan producer di hash `job:{id}` yang sama dengan status worker; worker hanya menimpa field miliknya.
- **Hasil basi**: bila blok diedit saat job berjalan, aset tetap dicatat (berguna sebagai cache) tetapi **tidak** dijadikan `active_audio_id` karena hash blok sudah berubah. Ada test.
- `GET /jobs/{id}` berstatus `done` tetapi file audio tidak ada → dilaporkan `failed` ("File audio hasil tidak ditemukan.").
- Handler global `RedisError` → 503 `{"detail": "Antrean tidak tersedia."}` ditambahkan di `main.py` (selain `include_router`).
- Klien Redis API memakai `socket_timeout=5`, `socket_connect_timeout=2`, `protocol=2`. API hanya memakai `LPUSH/HSET/GET/HGETALL` (tidak ada perintah blocking) sehingga tidak terkena bug BRPOP yang ditemukan di brief5.

Temuan di luar cakupan (tidak diperbaiki):
- Finalisasi `GET /jobs/{id}` memakai pola cek-lalu-buat tanpa kunci; dua polling serentak untuk job yang sama berpotensi membuat dua `MediaAsset` (SQLite menyerialkan penulisan sehingga risikonya kecil). Perbaikan penuh butuh unique constraint pada `metadata.job_id` (perubahan skema).
- Job yang macet di `queued` (worker mati) tidak kedaluwarsa sampai TTL 24 jam; `synthesis-status` akan menghitungnya `queued` selamanya. Perlu batas umur job atau tombol `force`.
- Tidak ada pembatalan job dan tidak ada SSE/WebSocket (sesuai "di luar cakupan"); frontend harus polling `GET /jobs/{id}` atau `synthesis-status`.
- `reference_audio_path` yang hilang dari disk baru ketahuan oleh worker (job `failed`), bukan oleh API.
