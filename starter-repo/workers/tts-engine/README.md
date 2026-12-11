# TTS Worker (`workers/tts-engine`)

Worker yang mengambil job dari Redis `queue:audio` dan memanggil sebuah `BaseTTSAdapter`.
Kontrak job: lihat docstring [job_protocol.py](job_protocol.py).

## Mode

| `TTS_BACKEND` | Adapter | Butuh GPU | Kegunaan |
|---|---|---|---|
| `mock` (default) | `MockTTSAdapter` (nada sinus) | Tidak | Pengembangan, CI, uji alur |
| `real` | `GPTSoVITSAdapter` (HTTP ke server GPT-SoVITS) | **Ya** (NVIDIA disarankan) | Suara kloning sungguhan |

`openvoice` belum diimplementasikan (`real` + `engine_type=openvoice` → `NotImplementedError`).

## Menjalankan

```bash
pip install -r requirements-dev.txt
pytest -q                                   # tanpa GPU/Redis asli
REDIS_TEST_URL=redis://localhost:6379/0 pytest -q   # + uji Redis asli (regresi BRPOP)

# worker (mock)
REDIS_URL=redis://localhost:6379/0 STORAGE_DIR=../../services/api-gateway/storage python worker.py
```

`STORAGE_DIR` **harus sama** dengan milik API Gateway (semua path di job relatif terhadapnya).

## Mode `real`: GPT-SoVITS

### Hal yang harus Anda ketahui sebelum memakainya
1. **Bahasa Indonesia tidak didukung resmi.** Kode sumber GPT-SoVITS (`TTS.py`) hanya menerima
   `auto, auto_yue, en, zh, ja, yue, ko, all_zh, all_ja, all_yue, all_ko`; nilai `id` ditolak.
   Adapter memakai `GPTSOVITS_TEXT_LANG=en` (aksara Latin) sebagai **pendekatan**. Bahasa Indonesia
   dieja cukup fonetis, tetapi aksen dan pelafalan **belum terbukti** layak: wajib didengar dengan
   `scripts/smoke_test_real.py`. Kamus pelafalan (`lexicon.json`) dan normalisasi angka membantu,
   namun tidak menggantikan dukungan bahasa.
2. **Audio referensi wajib 3–10 detik** (di luar itu server melempar error). Voice Vault menolak
   unggahan `gpt_sovits` di atas 10 detik; adapter memeriksanya lagi sebelum memanggil server.
3. **Transkrip referensi harus persis** isi audio; transkrip yang meleset menurunkan kualitas.
4. **Lisensi**: kode GPT-SoVITS berlisensi **MIT** (badge repositori). Lisensi **bobot model**
   (pretrained dan hasil fine-tune) **belum diverifikasi** — periksa kartu model sumber bobot sebelum
   dipakai komersial (NFR 2).

### Setup (di mesin ber-GPU)
1. Pasang GPT-SoVITS dari <https://github.com/RVC-Boss/GPT-SoVITS> mengikuti README-nya (Python
   3.10–3.12; kombinasi teruji README: PyTorch 2.5.1/CUDA 12.4, 2.7.0/CUDA 12.8). Unduh bobot pretrained.
2. Jalankan server: `python api_v2.py` (default `127.0.0.1:9880`).
3. Jalankan worker dengan `TTS_BACKEND=real`. Server dan worker harus berbagi filesystem, karena
   `ref_audio_path` yang dikirim adalah path absolut yang dibaca server.
4. Uji: `python scripts/smoke_test_real.py --ref suara.wav --ref-text "transkrip persis"`.

### Env
| Variabel | Default | Arti |
|---|---|---|
| `GPTSOVITS_URL` | `http://127.0.0.1:9880` | alamat server |
| `GPTSOVITS_TEXT_LANG` | `en` | bahasa teks & prompt (lihat catatan 1) |
| `GPTSOVITS_TIMEOUT_S` | `60` | batas waktu per blok |
| `GPTSOVITS_TOP_K` / `_TOP_P` / `_TEMPERATURE` | `15` / `1.0` / `1.0` | parameter inferensi |
| `GPTSOVITS_GPT_WEIGHTS` / `GPTSOVITS_SOVITS_WEIGHTS` | kosong | bobot hasil fine-tune (dipasang saat `load_model`) |

### Yang BELUM terverifikasi (butuh mesin ber-GPU)
Adapter diuji terhadap server **tiruan** yang meniru kontrak `api_v2.py` (unit test + soket HTTP
sungguhan). Belum dibuktikan: kualitas suara, aksen Indonesia, waktu render < 5 detik (KPI), serta
perilaku server asli pada kasus tepi.

## Menjalankan dengan suara asli (Windows, CPU)
1. `source /d/framedenstudio-tts/env.sh` (mengatur cache ke D: dan `PYTHONUTF8=1`).
2. Di `D:\framedenstudio-tts\GPT-SoVITS`: `..\venv\Scripts\python api_v2.py -a 127.0.0.1 -p 9880 -c ..\scripts\tts_cpu.yaml`
3. Di repo: `TTS_BACKEND=real bash scripts/dev.sh` lalu buka http://localhost:8000
