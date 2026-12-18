"""
Uji asap adapter VoxCPM2 ASLI (butuh paket voxcpm + GPU). Menghasilkan WAV untuk 5 kalimat uji dan
mencetak waktu render; kualitas dan pelafalan Bahasa Indonesia WAJIB didengar manusia.

Semua berjalan LOKAL; rekaman referensi tidak dikirim ke layanan luar.

Contoh:
  python scripts/smoke_test_voxcpm.py --ref C:/suara/saya.wav --ref-text "Halo, ini suara saya." --out ./smoke_voxcpm
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import soundfile as sf  # noqa: E402

from adapters.voxcpm import TTSEngineError, VoxCPMAdapter  # noqa: E402
from smoke_test_real import SENTENCES  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", required=True, type=Path, help="WAV referensi 3-30 detik")
    ap.add_argument("--ref-text", required=True, help="transkrip PERSIS dari audio referensi")
    ap.add_argument("--out", type=Path, default=Path("smoke_voxcpm"))
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    adapter = VoxCPMAdapter()
    print(f"Model: {adapter.model_id} | cfg={adapter.cfg_value} | timesteps={adapter.timesteps}")
    try:
        t0 = time.time()
        adapter.load_model()
        print(f"Model dimuat dalam {time.time() - t0:.1f} dtk")
        args.out.mkdir(parents=True, exist_ok=True)
        for idx, (label, text) in enumerate(SENTENCES):
            out = args.out / f"{idx + 1}_{label}.wav"
            t1 = time.time()
            adapter.synthesize(text, args.ref, args.ref_text, out, speed=args.speed, seed=args.seed)
            dur = sf.info(str(out)).duration
            took = time.time() - t1
            print(f"[{label:8}] {dur:5.1f} dtk audio | render {took:5.1f} dtk | RTF {took / dur:4.2f} | {out}")
    except TTSEngineError as exc:
        print(f"GAGAL: {exc}")
        return 1
    print("\nDengarkan semua file. Periksa: mirip suara referensi? pelafalan Indonesia wajar? angka/akronim benar?")
    return 0


if __name__ == "__main__":
    sys.exit(main())
