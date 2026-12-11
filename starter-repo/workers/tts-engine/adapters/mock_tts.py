import hashlib
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf

from .base_tts import BaseTTSAdapter

SAMPLE_RATE = 24000
SECONDS_PER_WORD = 0.35
MIN_DURATION_S = 0.4


class MockTTSAdapter(BaseTTSAdapter):
    """
    Adapter palsu tanpa GPU/model: menulis nada sinus dengan durasi sebanding jumlah kata.
    Deterministik: teks + speed yang sama selalu menghasilkan file identik.
    """

    def load_model(self) -> None:
        return None

    def extract_speaker_embedding(self, reference_audio_path: Path, output_embedding_path: Path) -> Path:
        output_embedding_path = Path(output_embedding_path)
        output_embedding_path.parent.mkdir(parents=True, exist_ok=True)
        rng = np.random.default_rng(1234)  # seed tetap -> deterministik
        np.save(output_embedding_path, rng.standard_normal(64).astype(np.float32))
        # np.save menambahkan ".npy" bila belum ada
        return output_embedding_path if output_embedding_path.suffix == ".npy" else output_embedding_path.with_suffix(
            output_embedding_path.suffix + ".npy"
        )

    def synthesize(
        self,
        text: str,
        reference_audio_path: Path,
        reference_text: str,
        output_wav_path: Path,
        speed: float = 1.0,
        embedding_path: Optional[Path] = None,
        seed: Optional[int] = None,
    ) -> Path:
        words = len(text.split())
        duration_s = max(MIN_DURATION_S, words * SECONDS_PER_WORD / max(speed, 0.01))
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        freq = 200.0 + (int.from_bytes(digest[:4], "big") % 400)  # 200-599 Hz

        n = int(round(duration_s * SAMPLE_RATE))
        t = np.arange(n) / SAMPLE_RATE
        wave = 0.3 * np.sin(2 * np.pi * freq * t)
        fade = min(int(0.01 * SAMPLE_RATE), n // 2)  # fade 10 ms agar tidak berbunyi klik
        if fade > 0:
            ramp = np.linspace(0.0, 1.0, fade)
            wave[:fade] *= ramp
            wave[-fade:] *= ramp[::-1]

        output_wav_path = Path(output_wav_path)
        output_wav_path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(output_wav_path), wave, SAMPLE_RATE, subtype="PCM_16")
        return output_wav_path
