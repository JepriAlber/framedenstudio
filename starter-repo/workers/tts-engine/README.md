# TTS Worker (`workers/tts-engine`)

Worker yang mengambil job dari Redis `queue:audio` dan memanggil sebuah `BaseTTSAdapter`.
Kontrak job: lihat docstring [job_protocol.py](job_protocol.py).

## Mode

| `TTS_BACKEND` | Adapter | Butuh GPU | Kegunaan |
|---|---|---|---|
| `mock` (default) | `MockTTSAdapter` (nada sinus) | Tidak | Pengembangan, CI, uji alur |
| `real` | `GPTSoVITSAdapter` (HTTP ke server GPT-SoVITS) | **Ya** (NVIDIA disarankan) | Suara kloning sungguhan |

Engine yang tersedia di mode `real`, dipilih lewat `engine_type` profil suara:

| `engine_type` | Cara kerja | Bahasa Indonesia | Referensi |
|---|---|---|---|
| `voxcpm` | Library `voxcpm` dijalankan **lokal** di worker (`adapters/voxcpm.py`) | Didukung resmi menurut README VoxCPM2 (belum diuji pada mesin ini) | 3-30 detik |
| `gpt_sovits` | HTTP ke server GPT-SoVITS | Tidak resmi (lihat catatan di bawah) | 3-10 detik |
| `openvoice` | belum diimplementasikan | - | - |

### VoxCPM2 (`engine_type=voxcpm`)

```bash
# 1) pasang PyTorch yang cocok dengan CUDA Anda (https://pytorch.org), lalu:
pip install -r requirements-voxcpm.txt
# 2) uji asap: 5 kalimat, hasilnya WAJIB didengar
python scripts/smoke_test_voxcpm.py --ref C:/suara/saya.wav --ref-text "Halo, ini suara saya." --out ./smoke_voxcpm
# 3) jalankan worker
TTS_BACKEND=real python worker.py
```

- Butuh Python 3.10-3.12. README VoxCPM menyebut VoxCPM2 (2B) memakai sekitar 8 GB VRAM dan CUDA 12+.
- Berjalan **lokal**: rekaman referensi tidak dikirim ke Space/API Hugging Face. Bobot diunduh sekali dari Hugging Face saat pertama dimuat.
- Env: `VOXCPM_MODEL` (default `openbmb/VoxCPM2`, boleh path lokal), `VOXCPM_CFG_VALUE` (2.0), `VOXCPM_TIMESTEPS` (10), `VOXCPM_LOAD_DENOISER` (0).
- VoxCPM tidak punya parameter kecepatan: slider kecepatan diterapkan sesudah sintesis dengan time-stretch (`pedalboard`).
- Mode kloning: "Ultimate Cloning" (audio + transkrip persis), jadi transkrip di Voice Vault harus akurat.

### Aplikasi di laptop, GPU di mesin lain (disarankan)

Laptop tanpa GPU NVIDIA tidak sanggup menjalankan VoxCPM2. Pisahkan: aplikasi + worker tetap di laptop,
model di mesin GPU lewat `voxcpm_server.py`. Rekaman referensi ikut dikirim ke mesin GPU pada tiap
permintaan, jadi **pakai hanya mesin milik sendiri lewat jaringan terenkripsi** (mis. Tailscale/VPN),
jangan membuka port ke internet publik.

**Di mesin GPU:**
```bash
pip install -r requirements-voxcpm.txt          # setelah PyTorch+CUDA terpasang
python -c "import secrets; print(secrets.token_urlsafe(32))"   # salin sebagai token
set VOXCPM_SERVER_TOKEN=<token>                 # WAJIB; server menolak start tanpa ini
set VOXCPM_SERVER_HOST=<alamat Tailscale mesin ini>   # default 127.0.0.1 (tidak terjangkau laptop)
python voxcpm_server.py                         # port 9890 (VOXCPM_SERVER_PORT)
```

**Di laptop** (worker), sebelum menjalankan `scripts/dev.sh`:
```bash
export TTS_BACKEND=real
export VOXCPM_REMOTE_URL=http://<alamat Tailscale mesin GPU>:9890
export VOXCPM_REMOTE_TOKEN=<token yang sama>
```
Bila `VOXCPM_REMOTE_URL` diisi, `engine_type=voxcpm` memakai server jarak jauh; bila kosong, memakai model lokal.

### Tanpa mesin GPU: Google Colab (gratis, sementara)

Buka [notebook Colab](https://colab.research.google.com/github/JepriAlber/framedenstudio/blob/main/starter-repo/workers/tts-engine/notebooks/voxcpm_server_colab.ipynb),
pilih runtime **GPU (T4)**, jalankan sel 1-4 berurutan. Sel 4 (`scripts/colab_bootstrap.py`) menyalakan server,
membuka tunnel HTTPS (cloudflared), dan mencetak tiga baris `export ...` untuk disalin ke terminal laptop.

Yang perlu diketahui:
- Rekaman suara dikirim ke mesin Colab (milik Google) pada tiap permintaan. Alamat tunnel **publik**; pelindungnya hanya token acak, jadi jangan bagikan output notebook.
- Sesi sementara: bisa terputus dan **alamat berubah setiap sesi** (isi ulang `VOXCPM_REMOTE_URL` di laptop).
- Tunnel cepat Cloudflare memutus respons yang lebih dari sekitar 100 detik; satu kalimat biasanya jauh di bawah itu, tetapi blok yang sangat panjang bisa kena.
- Belum diuji dengan VoxCPM asli di Colab (versi Python/CUDA Colab harus memenuhi syarat VoxCPM: Python 3.10-3.12, CUDA 12+).
- Alternatif berbayar tanpa batas sesi: sewa GPU per jam, lalu jalankan `voxcpm_server.py` seperti di atas.

Perilaku: server memproses **satu sintesis per waktu** (kunci GPU), menolak permintaan tanpa token (401),
membatasi ukuran referensi (25 MB) dan panjang teks, dan tidak membocorkan detail error internal.
`GET /health` terbuka tanpa token dan hanya mengembalikan nama model.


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
