# Brief 3: API Project & Scene Block (persist ke database)

- **Modul**: generate-voice
- **Status**: Selesai
- **Bergantung pada**: brief1, brief2
- **Estimasi**: 4–6 jam

## 1. Tujuan
Naskah bisa disimpan sebagai proyek berisi `scene_blocks` di database, dan diedit per blok. Ini fondasi untuk sintesis audio.

## 2. Konteks yang wajib dibaca
- `docs/03-DATABASE-AND-API-SPEC.md` (bagian 1 dan "Manajemen Proyek & Naskah")
- `app/models/database.py`, `app/main.py`, `app/core/script_parser.py`

## 3. File yang dibuat / diubah
(Path relatif ke `starter-repo/services/api-gateway/`.)

| Aksi | Path |
|------|------|
| Buat | `app/api/__init__.py`, `app/api/deps.py` (dependency `get_db`) |
| Buat | `app/api/projects.py` (router) |
| Buat | `app/api/blocks.py` (router) |
| Buat | `app/schemas.py` (model Pydantic request/response) |
| Ubah | `app/main.py` (hanya `include_router`) |
| Buat | `tests/test_projects_api.py` |

**Jangan sentuh**: `script_parser.py` (hanya dipanggil), skema tabel di `database.py` kecuali brief ini menyebutnya.

## 4. Spesifikasi

### Endpoint (prefix `/api/v1`)
| Method | Path | Body | Respons |
|--------|------|------|---------|
| POST | `/projects` | `{title, aspect_ratio="9:16", default_voice_id?}` | 201 + proyek |
| GET | `/projects/{id}` | — | proyek + `blocks` terurut `order_index` |
| POST | `/projects/{id}/parse-script` | `{raw_script, sentence_pause_ms=350, paragraph_pause_ms=650}` | 200 + daftar blok |
| PATCH | `/projects/{id}` | sebagian dari `{title, default_voice_id, global_seed}` | 200 + proyek; jika `default_voice_id` atau `global_seed` berubah → hitung ulang `audio_hash` **semua** blok proyek |
| PATCH | `/blocks/{id}` | sebagian dari `{raw_text, speech_speed, pause_after_ms, voice_profile_id}` | 200 + blok |
| DELETE | `/blocks/{id}` | — | 204; `order_index` sisa dirapatkan ulang (0..n-1) |
| POST | `/blocks/{id}/split` | `{position: int}` (indeks karakter di `raw_text`) | 200 + 2 blok |
| POST | `/blocks/merge` | `{block_ids: [a, b]}` (harus bersebelahan) | 200 + 1 blok |

### Aturan perilaku
1. `parse-script` **menggantikan** semua blok proyek (hapus lama → buat baru) dalam satu transaksi.
2. `PATCH` yang mengubah `raw_text` harus menghitung ulang `normalized_text` (pakai `script_parser` — jadikan satu instance bersama di `app/core/`, jangan buat instance baru per request).
3. **Setiap kali** `normalized_text`, `speech_speed`, atau `voice_profile_id` berubah, hitung ulang `audio_hash` via `ScriptParser.compute_block_hash(normalized_text, voice_id, speed, seed)` dengan `voice_id` = `block.voice_profile_id` atau `project.default_voice_id` atau `"default"`, dan `seed` = `project.global_seed`. Jangan hapus `active_audio_id` lama (cache dipakai brief6).
4. Validasi: `speech_speed` 0.75–1.5; `pause_after_ms` 0–10000; `raw_text` tidak boleh kosong. Pelanggaran → 422.
5. `default_voice_id` / `voice_profile_id` yang tidak ada di `voice_profiles` → 422 `"Profil suara tidak ditemukan."` (tabel `voice_profiles` sudah ada; endpoint pembuatnya di brief4, jadi di test sisipkan baris langsung lewat fixture `db`).
5b. ID tidak ditemukan → 404 dengan `{"detail": "..."}` berbahasa Indonesia.
6. Hindari duplikasi: logika hitung-hash dibuat sebagai satu fungsi `recompute_block(block, project)` di `app/core/` dan dipakai semua endpoint.

## 5. Langkah pengerjaan
1. Skema Pydantic → dependency DB → router proyek → router blok.
2. Tulis test per endpoint sambil jalan.

## 6. Kriteria selesai
- [ ] `pytest -q` lulus, termasuk test: buat proyek → parse 3 kalimat → 3 blok urut; PATCH teks mengubah `normalized_text` dan `audio_hash`; PATCH speed saja mengubah `audio_hash` tapi **tidak** `normalized_text`; DELETE merapatkan urutan; split/merge menghasilkan urutan benar; 404 & 422 bekerja.
- [ ] Swagger `/docs` menampilkan semua endpoint di atas.

## 7. Di luar cakupan
- Voice Vault, sintesis, Redis, autentikasi.
- Endpoint daftar proyek/hapus proyek.

## 8. Catatan untuk pengerja
- Pakai `Session` per request (dependency), commit eksplisit, rollback saat error.
- `raw_text` hasil split/merge: `merge` menggabungkan dengan satu spasi; `pause_after_ms` mengikuti blok terakhir.

## Temuan pengerja
Dikerjakan 2026-12-09. `pytest -q` → 58 passed (26 test baru untuk brief ini). `/openapi.json` memuat semua endpoint (diuji otomatis).

Keputusan implementasi:
- File tambahan di luar tabel brief: `app/core/shared.py` (instance `script_parser` tunggal) dan `app/core/block_service.py` (`recompute_block`, `ordered_blocks`, `reindex_blocks`). `main.py` kini mengimpor parser dari `shared.py` (dulu membuat instance sendiri) dan memanggil `include_router`.
- `recompute_block(block, project, renormalize=False)` satu-satunya tempat yang menghitung `audio_hash` (voice = `block.voice_profile_id` → `project.default_voice_id` → `"default"`, seed = `project.global_seed`).
- `PATCH` membedakan "field tidak dikirim" dari "dikirim `null`" lewat `model_fields_set`: `voice_profile_id: null` mengembalikan blok ke suara proyek (hash ikut berubah kembali).
- `pause_after_ms` **tidak** masuk hash (jeda bukan bagian audio blok), jadi PATCH jeda tidak memicu render ulang.
- `split`: bagian kiri tetap memakai ID asli dengan jeda 350 ms; bagian kanan blok baru, mewarisi jeda asli. `merge`: blok pertama bertahan, jeda mengikuti blok kedua. Keduanya menerima blok yang bersebelahan saja.
- `active_audio_id` tidak dihapus saat teks berubah (sesuai aturan 3; brief6 membandingkan hash aset dengan hash blok).
- Rute statis `/blocks/merge` didaftarkan sebelum `/blocks/{block_id}`.

Temuan di luar cakupan (tidak diperbaiki):
- `database.py` memakai `datetime.utcnow` (deprecated di Python 3.12) → 1 warning. Ganti ke `datetime.now(timezone.utc)` pada brief berikutnya yang menyentuh skema.
- `GET /projects/{id}` hanya mengembalikan satu proyek; belum ada daftar/hapus proyek (sesuai "di luar cakupan").
- Split tidak memeriksa apakah posisi memotong di tengah kata; itu keputusan UI.
