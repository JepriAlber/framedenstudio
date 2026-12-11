from pathlib import Path

import soundfile as sf

MIN_DURATION_S = 3.0
MAX_DURATION_S = 30.0
MIN_SAMPLE_RATE = 24000
MAX_CHANNELS = 2
_ALLOWED_SUBTYPES = {"PCM_16", "PCM_24", "PCM_32", "FLOAT", "DOUBLE"}


class SampleValidationError(ValueError):
    """Sampel suara referensi tidak memenuhi syarat Voice Vault."""


def validate_reference_sample(path: Path) -> dict:
    """Mengembalikan {duration_s, sample_rate, channels}. Raise SampleValidationError."""
    try:
        info = sf.info(str(path))
    except Exception as exc:  # bukan audio / korup
        raise SampleValidationError("File bukan audio WAV yang valid.") from exc

    if info.format != "WAV":
        raise SampleValidationError("File bukan audio WAV yang valid.")
    if info.subtype not in _ALLOWED_SUBTYPES:
        raise SampleValidationError("Format bit-depth tidak didukung (minimal 16-bit).")
    if info.duration < MIN_DURATION_S:
        raise SampleValidationError("Durasi sampel terlalu pendek (minimal 3 detik).")
    if info.duration > MAX_DURATION_S:
        raise SampleValidationError("Durasi sampel terlalu panjang (maksimal 30 detik).")
    if info.samplerate < MIN_SAMPLE_RATE:
        raise SampleValidationError("Sample rate terlalu rendah (minimal 24000 Hz).")
    if info.channels > MAX_CHANNELS:
        raise SampleValidationError("Maksimal 2 channel (mono/stereo).")

    return {
        "duration_s": round(float(info.duration), 3),
        "sample_rate": int(info.samplerate),
        "channels": int(info.channels),
    }
