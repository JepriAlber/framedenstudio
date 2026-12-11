import math
from math import gcd
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from pedalboard import Compressor, HighpassFilter, HighShelfFilter, NoiseGate, Pedalboard
from scipy.ndimage import minimum_filter1d, uniform_filter1d
from scipy.signal import resample_poly

from app.core.srt import build_srt

MIN_METER_SECONDS = 0.4  # blok minimum pengukur LUFS (BS.1770)
TRUE_PEAK_CEILING_DB = -1.0
_TRUE_PEAK_SAFETY_DB = 0.02  # margin agar kuantisasi PCM_24 tidak menembus langit-langit
_SILENCE_PEAK = 1e-6
_OVERSAMPLE = 4
_CHUNK_SECONDS = 10  # oversampling per potongan: memori tetap kecil untuk audio panjang
_CHUNK_PAD = 2048  # tumpang-tindih agar tepi filter tidak memengaruhi hasil
_LIMITER_WINDOW_MS = 20.0  # lookahead/attack = release (simetris, halus)
_MAX_LEVEL_ITERATIONS = 5
_LEVEL_EPS_LU = 0.1


def _oversampled_peak_per_sample(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    """Untuk tiap sampel: nilai absolut maksimum dari 4 sampel hasil oversampling (inter-sample peak)."""
    n = len(audio)
    out = np.empty(n, dtype=np.float32)
    chunk = int(_CHUNK_SECONDS * sample_rate)
    for start in range(0, n, chunk):
        end = min(n, start + chunk)
        lo, hi = max(0, start - _CHUNK_PAD), min(n, end + _CHUNK_PAD)
        up = resample_poly(audio[lo:hi].astype(np.float32), _OVERSAMPLE, 1)
        peaks = np.abs(up).reshape(-1, _OVERSAMPLE).max(axis=1)
        out[start:end] = peaks[start - lo : start - lo + (end - start)]
    return out


def true_peak_db(audio: np.ndarray, sample_rate: int = 44100) -> float:
    """True peak (dBTP) lewat oversampling 4x. -inf bila audio hening."""
    peak = float(np.max(_oversampled_peak_per_sample(audio, sample_rate))) if len(audio) else 0.0
    return 20.0 * math.log10(peak) if peak > 0 else float("-inf")


def limit_true_peak(audio: np.ndarray, sample_rate: int, ceiling_db: float) -> np.ndarray:
    """
    Limiter look-ahead offline. Gain reduction dihitung dari inter-sample peak, lalu dihaluskan:
    filter minimum (jendela W) diikuti rata-rata bergerak (jendela W) menjamin gain <= gain yang
    dibutuhkan di setiap sampel, tanpa lonjakan mendadak (distorsi minimal).
    Berbeda dari `pedalboard.Limiter` yang menambah gain dan berlangit-langit di 0 dBFS.
    """
    ceiling = 10 ** (ceiling_db / 20.0)
    peaks = _oversampled_peak_per_sample(audio, sample_rate)
    if float(peaks.max(initial=0.0)) <= ceiling:
        return audio
    need = np.minimum(1.0, ceiling / np.maximum(peaks, 1e-9)).astype(np.float32)
    window = max(3, int(sample_rate * _LIMITER_WINDOW_MS / 1000) | 1)
    gain = uniform_filter1d(minimum_filter1d(need, size=window, mode="nearest"), size=window, mode="nearest")
    return (audio * gain.astype(np.float32)).astype(np.float32)


class AudioMasteringPipeline:
    """
    Menyambung potongan audio blok (fade pendek + jeda hening) lalu menerapkan Auto-Mastering
    standar broadcast: HPF 80 Hz -> noise gate -> compressor 3:1 -> shelf EQ -> normalisasi LUFS
    (default -14.0) -> limiter -1.0 dB -> koreksi loudness -> pengaman true peak <= -1.0 dBTP.

    Timeline presisi: setiap blok hanya diberi fade-in/out sepanjang `crossfade_ms` lalu disambung
    tanpa tumpang-tindih, sehingga start/end SRT = posisi sampel sebenarnya.
    Hasil pengukuran terakhir ada di `self.last_report`.
    """

    def __init__(self, target_lufs: float = -14.0, sample_rate: int = 44100, tolerance_lu: float = 0.5):
        self.target_lufs = target_lufs
        self.sample_rate = sample_rate
        self.tolerance_lu = tolerance_lu
        self.last_report: Optional[Dict] = None
        self.board = Pedalboard(
            [
                HighpassFilter(cutoff_frequency_hz=80.0),
                NoiseGate(threshold_db=-50.0, ratio=10.0, attack_ms=1.0, release_ms=100.0),
                Compressor(threshold_db=-18.0, ratio=3.0, attack_ms=5.0, release_ms=60.0),
                HighShelfFilter(cutoff_frequency_hz=6000.0, gain_db=1.5),
            ]
        )

    # ---------- util ----------
    def _lufs(self, audio: np.ndarray) -> Optional[float]:
        """Integrated loudness; None bila terlalu pendek untuk diukur atau hening."""
        if len(audio) < int(MIN_METER_SECONDS * self.sample_rate):
            return None
        value = pyln.Meter(self.sample_rate).integrated_loudness(audio.astype(np.float64))
        return float(value) if np.isfinite(value) else None

    def _load_segment(self, path) -> np.ndarray:
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        mono = data.mean(axis=1)
        if sr != self.sample_rate:
            g = gcd(self.sample_rate, sr)
            mono = resample_poly(mono, self.sample_rate // g, sr // g).astype(np.float32)
        return mono

    def _apply_fades(self, seg: np.ndarray, crossfade_ms: int) -> np.ndarray:
        n = int(self.sample_rate * crossfade_ms / 1000)
        if n <= 0 or len(seg) < 2 * n:  # ucapan sangat pendek tidak dipangkas
            return seg
        seg = seg.copy()
        ramp = np.linspace(0.0, 1.0, n, endpoint=False, dtype=np.float32)
        seg[:n] *= ramp
        seg[-n:] *= ramp[::-1]
        return seg

    def _ms(self, samples: int) -> int:
        return int(round(samples * 1000 / self.sample_rate))

    # ---------- mastering ----------
    def _master(self, audio: np.ndarray) -> np.ndarray:
        sr = self.sample_rate
        ceiling_db = TRUE_PEAK_CEILING_DB - _TRUE_PEAK_SAFETY_DB
        base = self.board(audio, sr).astype(np.float32)

        loudness = self._lufs(base)
        if loudness is None:  # terlalu pendek untuk diukur: cukup amankan peak
            processed = limit_true_peak(base, sr, ceiling_db)
        else:
            # Normalisasi ke target, lalu limiter. Limiter menurunkan loudness pada materi yang peaky,
            # jadi gain dikoreksi iteratif pada sinyal SEBELUM limiter sampai loudness akhir mendekati target.
            gain_db = self.target_lufs - loudness
            best, best_err = base, float("inf")
            for _ in range(_MAX_LEVEL_ITERATIONS):
                candidate = limit_true_peak(base * np.float32(10 ** (gain_db / 20.0)), sr, ceiling_db)
                measured = self._lufs(candidate)
                if measured is None:
                    best = candidate
                    break
                err = abs(measured - self.target_lufs)
                if err < best_err:
                    best, best_err = candidate, err
                if err <= _LEVEL_EPS_LU:
                    break
                gain_db += self.target_lufs - measured
            processed = best

        # Pengaman terakhir: true peak (oversampling) tidak boleh melewati -1.0 dBTP.
        tp = true_peak_db(processed, sr)
        if tp > TRUE_PEAK_CEILING_DB:
            processed = processed * np.float32(10 ** ((ceiling_db - tp) / 20.0))
        return processed.astype(np.float32)

    def assemble_and_master(
        self,
        block_items: List[Dict],
        output_wav_path: Path,
        output_srt_path: Path,
        crossfade_ms: int = 15,
        mp3_path: Optional[Path] = None,
    ) -> Tuple[Path, Path, int]:
        """
        block_items: list dict dengan key:
          - audio_path: str | Path
          - raw_text: str
          - pause_after_ms: int
        Mengembalikan: (output_wav_path, output_srt_path, total_duration_ms).
        Bila `mp3_path` diisi, MP3 CBR ~320 kbps ditulis juga. Ringkasan (lufs, true_peak_db,
        total_duration_ms) ada di `self.last_report`.
        """
        if not block_items:
            raise ValueError("Tidak ada blok audio.")

        sr = self.sample_rate
        pieces: List[np.ndarray] = []
        srt_entries: List[Dict] = []
        cursor = 0  # dalam sampel

        for item in block_items:
            seg = self._apply_fades(self._load_segment(item["audio_path"]), crossfade_ms)
            srt_entries.append(
                {"start_ms": self._ms(cursor), "end_ms": self._ms(cursor + len(seg)), "text": item["raw_text"]}
            )
            pieces.append(seg)
            cursor += len(seg)

            pause_samples = int(round(int(item.get("pause_after_ms", 0) or 0) * sr / 1000))
            if pause_samples > 0:
                pieces.append(np.zeros(pause_samples, dtype=np.float32))
                cursor += pause_samples

        combined = np.concatenate(pieces)
        if float(np.max(np.abs(combined))) < _SILENCE_PEAK:
            raise ValueError("Audio hening: tidak bisa dinormalisasi.")
        total_ms = self._ms(cursor)

        processed = self._master(combined)
        self.last_report = {
            "lufs": self._lufs(processed),
            "true_peak_db": true_peak_db(processed, sr),
            "total_duration_ms": total_ms,
        }

        created: List[Path] = []
        try:
            output_wav_path = Path(output_wav_path)
            output_srt_path = Path(output_srt_path)
            output_wav_path.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(output_wav_path), processed, sr, subtype="PCM_24")
            created.append(output_wav_path)

            if mp3_path is not None:
                mp3_path = Path(mp3_path)
                mp3_path.parent.mkdir(parents=True, exist_ok=True)
                # compression_level 0.0 + CBR = ~320 kbps (butuh libsndfile >= 1.1; tanpa ffmpeg)
                sf.write(str(mp3_path), processed, sr, format="MP3", bitrate_mode="CONSTANT", compression_level=0.0)
                created.append(mp3_path)

            output_srt_path.parent.mkdir(parents=True, exist_ok=True)
            # write_bytes: tanpa terjemahan newline Windows (\n -> \r\n) agar file identik di semua OS.
            output_srt_path.write_bytes(build_srt(srt_entries).encode("utf-8"))
            created.append(output_srt_path)
        except Exception:
            for path in created:  # jangan tinggalkan keluaran parsial
                path.unlink(missing_ok=True)
            raise

        return output_wav_path, output_srt_path, total_ms
