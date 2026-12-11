# Brief 8: Adapter TTS asli (GPT-SoVITS) — *butuh GPU, kerjakan oleh developer senior / dengan supervisi*

- **Modul**: generate-voice
- **Status**: Review (adapter + uji tiruan selesai; verifikasi suara asli butuh GPU, belum dilakukan; lihat temuan bahasa Indonesia)
- **Bergantung pada**: brief5
- **Estimasi**: 1–2 hari (termasuk eksperimen kualitas)

## 1. Tujuan
Mengganti `MockTTSAdapter` dengan `GPTSoVITSAdapter` yang menghasilkan suara kloning nyata dalam Bahasa Indonesia, melalui kontrak `BaseTTSAdapter` yang sama, sehingga API Gateway tidak berubah.

## 2. Keputusan yang harus diambil **sebelum** dikerjakan (oleh pemilik proyek)
- [ ] Engine awal: GPT-SoVITS atau OpenVoice? (rekomendasi: GPT-SoVITS untuk kualitas prosodi; OpenVoice sebagai fallback cepat.)
- [ ] Mode: memanggil server inferensi GPT-SoVITS lokal lewat HTTP (`api_v2.py`) **atau** impor langsung sebagai pustaka. Rekomendasi: **HTTP lokal** karena dependensi PyTorch terisolasi dari worker.
- [ ] Verifikasi lisensi kode dan bobot yang dipakai (NFR 2: wajib MIT/Apache/BSD) dan catat di `docs/`.
- [ ] GPU yang tersedia (VRAM) dan versi CUDA.

## 3. File yang dibuat / diubah
(Path relatif ke `starter-repo/workers/tts-engine/`.)

| Aksi | Path |
|------|------|
| Buat | `adapters/gpt_sovits.py` |
| Ubah | `adapters/registry.py` (`TTS_BACKEND=real` → adapter asli) |
| Buat | `README.md` (cara setup engine, download bobot, env var) |
| Buat | `tests/test_gpt_sovits_adapter.py` (unit test dengan HTTP di-mock) |
| Buat | `scripts/smoke_test_real.py` (uji manual dengan GPU) |

## 4. Spesifikasi
- Implementasi `load_model`, `extract_speaker_embedding`, `synthesize` sesuai `base_tts.py`.
- Teks sudah ternormalisasi dari API; adapter **tidak** menormalisasi lagi.
- `speed` dipetakan ke parameter engine; hasil akhir WAV mono, sample rate dicatat. Resample ke 24 kHz bila perlu.
- Parameter inferensi (`top_k`, `top_p`, `temperature`) dari env/konfigurasi, bukan hard-code.
- Timeout per blok (default 60 s) → error jelas, worker lanjut ke job berikutnya.
- Setelah job, bebaskan cache CUDA bila engine berjalan in-process.
- Teks > ~150 karakter: log peringatan (parser seharusnya sudah memecah).

## 5. Kriteria selesai
- [ ] Unit test (HTTP di-mock) lulus.
- [ ] `smoke_test_real.py` menghasilkan WAV dari 5 kalimat uji (termasuk angka/akronim) dan dinilai manual: tidak ada kata terlewat/berulang parah.
- [ ] Waktu render 1 blok pendek < 5 s pada GPU target (KPI "Efisiensi Revisi").
- [ ] Alur E2E: upload voice → parse → synthesize-all → export master, dengan suara nyata.
- [ ] Catatan lisensi ditulis.

## 6. Di luar cakupan
- Fine-tuning suara pribadi, OpenVoice (brief terpisah bila dipilih), UI.

## Temuan pengerja
Dikerjakan 2026-12-09 **tanpa GPU**: mesin pengembang tidak punya GPU NVIDIA (`nvidia-smi` tidak ada) dan sisa disk 14 GB. Yang dikerjakan = adapter + uji terhadap server **tiruan**. Kualitas suara asli **belum teruji**.

### Keputusan (bagian 2) — saya memakai rekomendasi brief karena belum dijawab; mohon dikonfirmasi
- [x] Engine awal: **GPT-SoVITS** (OpenVoice belum ada; `real` + `openvoice` → `NotImplementedError`).
- [x] Mode: **HTTP lokal** (`api_v2.py`, port 9880), PyTorch terisolasi dari worker.
- [ ] **Lisensi**: kode GPT-SoVITS **MIT** (badge repositori). Lisensi **bobot model belum diverifikasi** (NFR 2). Wajib diperiksa sebelum komersial.
- [ ] GPU/VRAM/CUDA: **tidak diketahui** (mesin ini tanpa NVIDIA). README GPT-SoVITS menyebut kombinasi teruji PyTorch 2.5.1/CUDA 12.4 dan 2.7.0/CUDA 12.8, tanpa angka VRAM minimum.

### ⚠ Temuan besar yang mengubah asumsi proyek
1. **GPT-SoVITS tidak mendukung Bahasa Indonesia secara resmi.** Dari `TTS_Config`: `v2_languages = ["auto","auto_yue","en","zh","ja","yue","ko","all_zh","all_ja","all_yue","all_ko"]` dan `run()` melakukan `assert text_lang in languages`; `id` ditolak. PRD (KPI akurasi pelafalan > 95%) mengasumsikan sebaliknya. Adapter memakai `text_lang="en"` (aksara Latin) sebagai **pendekatan yang belum terbukti**; wajib didengar. **Keputusan produk yang diperlukan** bila kualitas tidak layak: (a) fine-tune GPT-SoVITS pada data Indonesia, (b) engine lain yang mendukung Indonesia (mis. XTTS/Piper/MMS, **lisensinya perlu dicek** karena beberapa non-komersial), atau (c) terima aksen.
2. **Referensi wajib 3–10 detik** (`TTS.py`: `OSError` bila di luar 48.000–160.000 sampel @16 kHz), sedangkan Voice Vault (brief4) menerima sampai 30 detik (PRD FR-1.1). Diperbaiki: unggahan `gpt_sovits` > 10 s kini ditolak (422) dengan test; `openvoice` tetap 30 s. Adapter juga memvalidasi lokal agar tidak membuang waktu GPU.
3. **Kontrak tanpa `seed`**: `BaseTTSAdapter.synthesize()` tidak punya parameter `seed`, padahal seed ikut hash cache dan sudah dikirim di job → seed sama tidak bisa menghasilkan audio sama. Ditambah parameter opsional `seed: Optional[int] = None` (kompatibel mundur) di `base_tts.py`, `MockTTSAdapter`, dan diteruskan oleh worker; GPT-SoVITS memakai `seed` (−1 = acak). Ada test bahwa seed dari job sampai ke server.

### Yang terverifikasi
- `pytest -q` worker → **48 passed, 1 skipped** (+22 test adapter); api-gateway → **148 passed, 1 skipped**.
- Kontrak HTTP diambil dari **kode sumber** `api_v2.py`/`TTS.py` (bukan hanya README): field `/tts`, `media_type=wav`, error JSON 400 `{"message","Exception"}`, `/set_gpt_weights` dan `/set_sovits_weights`, port 9880.
- Adapter dijalankan lewat **soket HTTP sungguhan** ke server tiruan (`http.server`) melalui `worker.process_one`: job normal `done`; job yang dijawab 400 "CUDA out of memory" → `failed` dengan pesan server dan job berikutnya tetap jalan; `seed`/`speed` sampai ke server; file parsial/`.part` tidak tertinggal.
- Jalur galat `scripts/smoke_test_real.py`: server mati → pesan jelas + exit 1; `GPTSOVITS_TEXT_LANG=id` → ditolak dini.

### Yang BELUM terpenuhi (kriteria selesai bagian 5)
- [ ] `smoke_test_real.py` menghasilkan 5 WAV dan dinilai manual → **butuh GPU + GPT-SoVITS terpasang**.
- [ ] Waktu render 1 blok pendek < 5 s pada GPU target.
- [ ] Alur E2E dengan suara nyata (upload → parse → synthesize-all → export master).
- [ ] Catatan lisensi bobot model.
(Kriteria "unit test HTTP di-mock lulus" **terpenuhi**.)

### Keputusan implementasi
- `extract_speaker_embedding`: GPT-SoVITS zero-shot tidak punya embedding terpisah (membaca audio+transkrip tiap request). Metode ini memvalidasi referensi dan menulis berkas penanda JSON agar kontrak terpenuhi; API belum memanggilnya (`embedding_path` voice tetap `NULL`).
- Tidak ada resampling ke 24 kHz seperti tertulis di brief: GPT-SoVITS v2 keluar ±32 kHz dan `AudioMasteringPipeline` sudah me-resample campuran sample rate ke 44,1 kHz (diuji di brief7); resampling tambahan hanya menambah kerugian.
- `text_split_method` **tidak dikirim** (memakai default server) karena nilai alternatifnya belum saya verifikasi; teks dari parser sudah satu kalimat.
- Peringatan teks > 150 karakter dari brief belum dibuat (tidak ada logger di adapter); parser memecah per kalimat sehingga jarang terjadi.
- `docker-compose.yml` belum punya service worker/GPT-SoVITS; worker dijalankan manual (lihat `workers/tts-engine/README.md`).

Temuan di luar cakupan (tidak diperbaiki):
- `reference_text` tidak divalidasi terhadap audio (butuh ASR); transkrip meleset menurunkan kualitas kloning.
- Teks yang dikirim ke model sudah dieja fonetik oleh `lexicon.json` (mis. "yu ai yu eks") dengan asumsi pelafalan Indonesia; dengan `text_lang="en"` mesin akan membacanya dengan fonem Inggris. Perlu diuji apakah ejaan Indonesia atau ejaan berbunyi-Inggris lebih baik.

### Hasil uji suara asli (2026-12-09, CPU i7-1185G7, tanpa GPU)
- GPT-SoVITS v2 (`api_v2.py`, `text_lang="en"`) terpasang di `D:\framedenstudio-tts`; pipeline penuh Studio -> Redis -> worker real -> adapter -> server -> export master terbukti (master -14,07 LUFS, true peak -1,02 dBTP).
- Kecepatan: render ±1,1-1,3x durasi audio (rata-rata 13 dtk/blok). Target < 5 dtk TIDAK tercapai tanpa GPU.
- `pyopenjtalk` dan `jieba_fast` gagal dipasang (butuh kompilasi); `jieba_fast` diganti shim ke `jieba`. Hanya memengaruhi teks Jepang/Mandarin.
- Torch harus >= 2.6 (transformers menolak torch.load pada 2.5). Server harus dijalankan dengan `PYTHONUTF8=1`, kalau tidak server crash saat mencetak aksara Mandarin di konsol Windows dan mengembalikan WAV senyap 1 detik berstatus 200.
- Bug adapter ditemukan dan diperbaiki: audio senyap/terlalu pendek untuk panjang teks kini ditolak (test regresi ditambahkan).
- BELUM dinilai: aksen Indonesia, kemiripan suara, dan angka/akronim. Perlu penilaian telinga pemilik suara (file di `D:\framedenstudio-tts\out\`). Lisensi bobot model belum diverifikasi.
