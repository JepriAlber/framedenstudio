# Brief 2: Perkuat Script Parser, Kamus Pelafalan, dan Hash Cache

- **Modul**: generate-voice
- **Status**: Selesai
- **Bergantung pada**: brief1 (harness test)
- **Estimasi**: 3–5 jam

## 1. Tujuan
`script_parser.py` menghasilkan teks ternormalisasi yang benar untuk kasus umum Bahasa Indonesia (QA-02, QA-03), kamus pelafalan tidak salah baca, dan hash cache sesuai PRD FR-1.3 (`teks_ternormalisasi + voice_profile_id + speed + seed`). Seluruhnya dibuktikan oleh unit test.

## 2. Konteks yang wajib dibaca
- `docs/01-PRD-Multimodal-Studio.md` FR-1.2 dan FR-1.3
- `docs/04-ROADMAP-AND-QA-CHECKLIST.md` QA-02, QA-03
- `starter-repo/services/api-gateway/app/core/script_parser.py`
- `starter-repo/services/api-gateway/app/core/lexicon.json`

## 3. File yang dibuat / diubah
| Aksi | Path |
|------|------|
| Ubah | `app/core/script_parser.py` |
| Ubah | `app/core/lexicon.json` (hanya jika perlu, lihat 4.2) |
| Buat | `tests/test_script_parser.py` |

(Semua path relatif ke `starter-repo/services/api-gateway/`.)

**Jangan sentuh**: `main.py`, `database.py`, `audio_dsp.py`.

## 4. Spesifikasi

### 4.1 Bug yang harus diperbaiki
1. **Urutan kamus**: `"UI"` diterapkan sebelum `"UI/UX"`, sehingga `UI/UX` → `yu ai/yu eks`. Terapkan entri kamus dari **kunci terpanjang ke terpendek**.
2. **Kasus huruf**: pencocokan kamus saat ini `re.IGNORECASE`, sehingga kata biasa **"api"** (= fire) dibaca "e pi ai". Aturan baru: kunci yang seluruhnya huruf kapital (akronim: `AI`, `API`, `GPU`) dicocokkan **case-sensitive**. Kunci campuran (`YouTube`, `WhatsApp`, `SaaS`, `TikTok`, `Shopee`) tetap case-insensitive.
3. **Hash tanpa seed**: ubah signature menjadi
   ```python
   @staticmethod
   def compute_block_hash(normalized_text: str, voice_id: str = "default",
                          speed: float = 1.0, seed: int = 42) -> str
   ```
   payload `f"{normalized_text}|{voice_id}|{speed:.2f}|{seed}"`. Pertahankan pemanggilan lama (argumen default tetap jalan).
4. **Angka desimal**: `3,5` → `tiga koma lima`; `0,25` → `nol koma dua lima` (digit setelah koma dibaca satu per satu). Tidak boleh merusak pemisah ribuan `10.000`.
5. **Rupiah**: `Rp250.500` → `dua ratus lima puluh ribu lima ratus rupiah`; `Rp 1.500.000,-` tidak boleh error (buang `,-`). Titik akhir kalimat setelah angka (`...Rp150.000.`) tidak boleh ikut tertelan ke angka.
6. **Persentase desimal**: `12,5%` → `dua belas koma lima persen`.

### 4.2 Perluasan kecil
- Tambahkan simbol (diterapkan **sebelum** kamus): `&` → `dan`, `#` diikuti huruf → `tagar `. Hanya dua ini. Simbol lain (`+`, `@`, `/`) **jangan** disentuh; catat di Temuan bila menurut Anda perlu.
- Tambahkan ke `lexicon.json` minimal 10 entri baru yang umum untuk kreator konten (mis. `CTA`, `SEO`, `HP`, `APK`, `Wi-Fi`, `Instagram`, `Facebook`). Ejaan fonetik Indonesia; pastikan JSON tetap valid.

### 4.3 Tanda tangan publik tidak boleh berubah
`ScriptParser.parse(text, sentence_pause_ms, paragraph_pause_ms) -> List[Dict]` dengan key `order_index, raw_text, normalized_text, pause_after_ms, audio_hash`. Endpoint `/api/v1/utils/parse-script` harus tetap jalan.

## 5. Langkah pengerjaan
1. Tulis test **dulu** (gagal), per bug di 4.1.
2. Perbaiki kode sampai lulus.
3. Tambah entri kamus + simbol.

## 6. Kriteria selesai
- [ ] `pytest tests/test_script_parser.py -q` lulus; minimal tes berikut ada:
  - QA-02: `"Harganya Rp250.500 atau diskon 15%."` → `"Harganya dua ratus lima puluh ribu lima ratus rupiah atau diskon lima belas persen."`
  - QA-03: `"Pakai API dan UI/UX terbaik"` → mengandung `e pi ai` dan `yu ai yu eks`
  - `"Api unggun menyala"` → `api` **tidak** berubah
  - angka 0, 11, 12, 100, 101, 1000, 1999, 2025, 1.000.000 dibaca benar
  - `compute_block_hash`: seed berbeda → hash berbeda; input sama → hash sama
  - naskah 2 paragraf: jeda `650` di akhir paragraf pertama, `0` di blok terakhir
- [ ] Semua test brief1 masih lulus.

## 7. Di luar cakupan
- Tanggal/jam (`17 Agustus 2025`, `10.30`) — dikerjakan nanti jika diperlukan.
- Penyimpanan ke database (brief3).
- Menyentuh TTS.

## 8. Catatan untuk pengerja
- Pecah kalimat pakai regex lama sudah cukup; **singkatan seperti "dr." atau "No."** bisa terpecah salah. Jangan diperbaiki sekarang, cukup catat di Temuan.
- Bahasa Indonesia: `1000–1999` memakai "seribu ...", bukan "satu ribu".

## Temuan pengerja
Dikerjakan 2026-12-09 (test ditulis dulu: 9 gagal → setelah perbaikan seluruh suite 31 passed).

Keputusan implementasi:
- Kamus diterapkan **satu kali lewat** dengan satu regex alternasi (kunci terpanjang dulu), bukan loop per kunci. Dengan begitu `UI/UX` menang atas `UI`, dan hasil pengganti tidak diproses ulang oleh kunci lain.
- Aturan akronim = `term.isupper()`. `AI`, `API`, `UI/UX`, `HP`, dll. case-sensitive; `YouTube`, `Wi-Fi`, `Facebook`, dll. case-insensitive.
- Tambahan di luar daftar brief: kunci huruf kecil `dll` dan `dsb`. Tanpa itu, `dll` / `dsb` (penulisan umum) tidak lagi terbaca karena `DLL` / `DSB` kini case-sensitive.
- Kamus bertambah 15 entri (total 34): `CTA, SEO, CEO, HP, APK, USB, PDF, URL, Wi-Fi, Facebook, Instagram, Google, Gmail, dll, dsb`.
- Rupiah, persen, dan desimal berbagi satu pola bilangan (`10.000` dan `10.000,5` sama-sama didukung).

Temuan di luar cakupan (tidak diperbaiki):
- Nol di depan hilang: `007` → "tujuh". Kode, nomor telepon, dan PIN seharusnya dibaca per digit.
- Pemecah kalimat akan memotong di singkatan berakhir titik (`dll.`, `dr.`, `No.`) → blok salah.
- Akronim huruf kecil tidak dikonversi (`ui/ux`, `api`) — disengaja demi kata biasa seperti "api".
- Server `uvicorn` tidak auto-reload; restart setelah mengubah `lexicon.json` atau kode parser.

Bug tambahan yang ditemukan saat uji manual dan **sudah diperbaiki** (di luar daftar brief, tapi sangat umum di naskah): `Rp1,5 juta` sebelumnya menjadi "satu rupiah,lima juta"; kini "satu koma lima juta rupiah" (satuan `ribu|juta|miliar|milyar|triliun`). Ada 2 test untuk ini. Total suite: 32 passed.
