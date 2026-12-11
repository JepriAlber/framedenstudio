"""
Uji asap adapter GPT-SoVITS ASLI (butuh server GPT-SoVITS + GPU). Tidak otomatis lulus/gagal soal
kualitas: skrip ini menghasilkan WAV untuk 5 kalimat uji, mengukur waktu render, lalu menampilkan
daftar periksa untuk DIDENGAR manusia.

Contoh:
  python scripts/smoke_test_real.py --ref C:/suara/saya.wav --ref-text "Halo, ini suara saya." --out ./smoke_out

Env opsional: GPTSOVITS_URL, GPTSOVITS_TEXT_LANG (default 'en'; 'id' tidak didukung GPT-SoVITS),
GPTSOVITS_TOP_K / TOP_P / TEMPERATURE, GPTSOVITS_GPT_WEIGHTS / SOVITS_WEIGHTS.
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import soundfile as sf  # noqa: E402

from adapters.gpt_sovits import GPTSoVITSAdapter, TTSEngineError  # noqa: E402

# Teks SUDAH ternormalisasi (seperti keluaran script_parser): angka dieja, akronim fonetik.
SENTENCES = [
    ("pendek", "Halo semuanya, selamat datang kembali."),
    ("angka", "Harganya dua ratus lima puluh ribu lima ratus rupiah atau diskon lima belas persen."),
    ("akronim", "Pakai e pi ai dan yu ai yu eks terbaik untuk proyek kamu."),
    ("panjang", "Hari ini kita akan belajar bagaimana membuat video yang menarik, mulai dari menulis naskah, merekam suara, sampai menyusun gambar menjadi satu cerita."),
    ("tanya", "Apakah kamu sudah siap untuk memulai?"),
]
RENDER_TARGET_S = 5.0  # KPI PRD: re-render 1 blok < 5 detik pada GPU lokal


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", required=True, type=Path, help="WAV referensi 3-10 detik")
    ap.add_argument("--ref-text", required=True, help="transkrip PERSIS dari audio referensi")
    ap.add_argument("--out", type=Path, default=Path("smoke_out"))
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    adapter = GPTSoVITSAdapter()
    print(f"Server: {adapter.base_url} | text_lang: {adapter.text_lang}")
    try:
        adapter.load_model()
        args.out.mkdir(parents=True, exist_ok=True)
        rows = []
        for idx, (label, text) in enumerate(SENTENCES):
            out = args.out / f"{idx + 1}_{label}.wav"
            t0 = time.perf_counter()
            adapter.synthesize(text, args.ref, args.ref_text, out, speed=args.speed, seed=args.seed)
            elapsed = time.perf_counter() - t0
            info = sf.info(str(out))
            rows.append((label, elapsed, info.duration, info.samplerate, out))
            print(f"  [{label:8s}] render {elapsed:5.1f}s | audio {info.duration:5.2f}s | {info.samplerate} Hz | {out}")
    except TTSEngineError as exc:
        print(f"GAGAL: {exc}", file=sys.stderr)
        return 1

    # Render pertama ikut memanaskan model; KPI dinilai dari render berikutnya.
    warm = [r[1] for r in rows[1:]]
    slowest = max(warm)
    print(f"\nWaktu render (di luar render pertama): rata-rata {sum(warm) / len(warm):.1f}s, terlama {slowest:.1f}s "
          f"-> KPI < {RENDER_TARGET_S:g}s: {'LULUS' if slowest < RENDER_TARGET_S else 'BELUM'} (blok 'panjang' wajar lebih lambat)")
    print("\nDENGARKAN tiap file, lalu isi (catat di brief8 bagian Temuan):")
    print("  [ ] tidak ada kata terlewat / berulang parah")
    print("  [ ] angka terdengar benar ('dua ratus lima puluh ribu ...')")
    print("  [ ] akronim ('e pi ai', 'yu ai yu eks') terdengar wajar")
    print("  [ ] aksen/pelafalan Indonesia dapat diterima (text_lang='en' adalah pendekatan, BUKAN dukungan resmi)")
    print("  [ ] suara mirip pemilik referensi; tanpa distorsi / desis berlebihan")
    return 0


if __name__ == "__main__":
    sys.exit(main())
