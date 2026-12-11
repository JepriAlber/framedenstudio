# Brief 1: Stabilkan fondasi starter-repo (app bisa jalan + test harness)

- **Modul**: generate-voice
- **Status**: Selesai (pengecualian: `docker build` belum diverifikasi, Docker tidak terpasang)
- **Bergantung pada**: tidak ada
- **Estimasi**: 2–3 jam

## 1. Tujuan
Setelah brief ini, `uvicorn app.main:app` berjalan tanpa error, `GET /health` dan `POST /api/v1/utils/parse-script` berfungsi, dan `pytest` bisa dijalankan dengan satu test dasar lulus. Starter-repo saat ini punya bug yang membuat app gagal start.

## 2. Konteks yang wajib dibaca
- `README.md` (bagian Quick Start)
- `starter-repo/services/api-gateway/app/main.py`
- `starter-repo/services/api-gateway/app/models/database.py`
- `starter-repo/docker-compose.yml`

## 3. File yang dibuat / diubah
| Aksi | Path |
|------|------|
| Ubah | `starter-repo/services/api-gateway/app/models/database.py` |
| Ubah | `starter-repo/services/api-gateway/requirements.txt` |
| Buat | `starter-repo/services/api-gateway/requirements-dev.txt` |
| Buat | `starter-repo/services/api-gateway/pytest.ini` |
| Buat | `starter-repo/services/api-gateway/tests/__init__.py` |
| Buat | `starter-repo/services/api-gateway/tests/conftest.py` |
| Buat | `starter-repo/services/api-gateway/tests/test_health.py` |
| Buat | `starter-repo/services/api-gateway/tests/test_config.py` |
| Buat | `starter-repo/services/api-gateway/app/core/config.py` |
| Buat | `starter-repo/services/api-gateway/Dockerfile` |

**Jangan sentuh**: `script_parser.py`, `audio_dsp.py`, `lexicon.json`, `workers/*`.

## 4. Spesifikasi

### 4.1 Bug yang harus diperbaiki
1. `database.py`, kolom `MediaAsset.duration_ms`: `Nullable=True` → `nullable=True` (huruf kecil). Ini menyebabkan `TypeError` saat import.
2. `database.py`: `SceneBlock.active_*_id` sengaja tanpa FK ke `media_assets` (hindari circular FK `scene_blocks` ↔ `media_assets`). Jangan ubah; cukup tambahkan komentar singkat alasannya.
3. `main.py` memakai `@app.on_event("startup")` yang deprecated di FastAPI baru. Ganti dengan `lifespan` context manager. Perilaku tetap: membuat folder storage + `init_db()`.
4. Path storage relatif (`./storage`) bergantung pada working directory. Buat `app/core/config.py` berisi:
   ```python
   from pathlib import Path
   STORAGE_DIR = Path(os.getenv("STORAGE_DIR", "./storage")).resolve()
   ```
   dan pakai `STORAGE_DIR` di `main.py` + `database.py` (`DATABASE_URL` dari env, default SQLite di `STORAGE_DIR/framedenstudio.db`). `config.py` wajib membuat folder `STORAGE_DIR` saat di-import (sebelum engine dipakai).

**Konvensi path (berlaku untuk semua brief)**: path file yang disimpan di database atau dikirim antar-service selalu **relatif terhadap `STORAGE_DIR`** (mis. `voice_samples/abc.wav`), tidak pernah absolut. Tambahkan helper di `config.py`:
```python
def resolve_storage_path(rel: str) -> Path:
    """Gabungkan dengan STORAGE_DIR; raise ValueError jika hasilnya keluar dari STORAGE_DIR."""
```

### 4.2 Dockerfile
`python:3.11-slim`, install `ffmpeg` dan `libsndfile1` via apt, `pip install -r requirements.txt`, `WORKDIR /app`, `CMD uvicorn app.main:app --host 0.0.0.0 --port 8000`. Struktur sesuai `docker-compose.yml` (volume `app/app` dan `storage`).

### 4.3 Test harness
- `requirements-dev.txt`: `-r requirements.txt`, `pytest`, `httpx`, `fakeredis`.
- `conftest.py`: set env `STORAGE_DIR` ke folder sementara **di tingkat modul, sebelum import `app.*`** (engine dibuat saat import, jadi tidak bisa diganti per test). Fixture `client` (`fastapi.testclient.TestClient`) memanggil `Base.metadata.drop_all` lalu `create_all` sebelum tiap test agar DB bersih. Tambahkan juga fixture `db` (Session) yang dipakai brief berikutnya.
- Tambahkan `tests/test_config.py`: `resolve_storage_path("../x")` → `ValueError`; `resolve_storage_path("a/b.wav")` berada di dalam `STORAGE_DIR`.
- `test_health.py`: test `/health` mengembalikan 200 + `status == "ok"`; test `POST /api/v1/utils/parse-script` dengan `{"raw_script": "Halo dunia. Apa kabar?"}` mengembalikan `total_blocks == 2`.

## 5. Langkah pengerjaan
1. Buat venv, `pip install -r requirements-dev.txt`. Jika `pedalboard`/`pyloudnorm` gagal di-install, catat di bagian Catatan dan **jangan** menghapusnya dari requirements.
2. Perbaiki bug 4.1 satu per satu; jalankan `uvicorn` setelah tiap perbaikan.
3. Tulis config, Dockerfile, harness test.
4. Jalankan `pytest`.

## 6. Kriteria selesai
- [ ] `cd starter-repo/services/api-gateway && uvicorn app.main:app --port 8000` start tanpa error/warning deprecation `on_event`.
- [ ] `curl localhost:8000/health` → `status: ok`.
- [ ] `pytest -q` → semua lulus (min. 2 test).
- [ ] `docker build starter-repo/services/api-gateway` sukses (jika Docker tersedia; jika tidak, tulis di catatan).
- [ ] File `storage/framedenstudio.db` terbentuk di lokasi `STORAGE_DIR`, bukan di folder acak.

## 7. Di luar cakupan
- Endpoint baru, logika parser, worker, Redis.
- Migrasi Alembic (belum dipakai di MVP).

## 8. Catatan untuk pengerja
- `docker-compose.yml` memakai `env_file: .env`; salin `.env.example` menjadi `.env` bila ingin menjalankan compose (jangan commit `.env`). Atribut `version:` di compose sudah obsolete tapi tidak berbahaya; biarkan.
- Jangan ubah nama tabel/kolom; skema mengikuti `docs/03-DATABASE-AND-API-SPEC.md`.
- Jika menemukan bug lain di luar daftar, **catat** di bagian bawah file ini (bagian "Temuan"), jangan diperbaiki diam-diam.

## Temuan pengerja
Dikerjakan 2026-12-09. Hasil:
- `pytest -q` → 5 passed. Server `uvicorn` start bersih; `/health` dan `/api/v1/utils/parse-script` dicoba lewat curl dan berfungsi (QA-02 sudah terlihat benar pada contoh `Rp250.500` / `15%`).
- Semua dependensi (termasuk `pedalboard`, `pyloudnorm`) terpasang tanpa masalah di Python 3.12.0.
- **Docker tidak tersedia** di mesin ini, jadi `docker build` **belum diverifikasi**. Dockerfile sudah ditulis sesuai spesifikasi.
- Semua poin 4.1 sudah dikerjakan (`nullable`, komentar FK, `lifespan`, `config.py`). Tidak ditemukan bug lain di luar daftar.
- `TestClient` memberi peringatan: `httpx` deprecated di Starlette versi terbaru (saran: `httpx2`). Hanya peringatan; belum diubah.
- Menjalankan uvicorn dari folder `services/api-gateway` membuat `./storage` **di dalam folder itu** (default `STORAGE_DIR=./storage` relatif ke cwd). `.gitignore` starter-repo hanya mengabaikan `storage/` di root starter-repo, jadi folder ini belum ter-ignore. **Ditutup**: pola `services/*/storage/` ditambahkan ke `.gitignore` starter-repo.
