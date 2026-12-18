"""
Adapter VoxCPM2 (OpenBMB) untuk kloning suara: model dijalankan LOKAL lewat library `voxcpm`.

Sengaja tidak memakai Space/API Hugging Face: rekaman referensi adalah data biometrik pribadi dan
tidak boleh meninggalkan mesin ini tanpa keputusan eksplisit pemiliknya.

Mode kloning yang dipakai: "Ultimate Cloning" (audio referensi + transkrip persis), karena Voice Vault
selalu menyimpan transkrip. Sesuai saran README VoxCPM, klip yang sama dikirim sebagai
`prompt_wav_path` dan `reference_wav_path`.

Catatan perilaku (dari README VoxCPM, belum diuji pada mesin ini):
- Tidak ada parameter kecepatan. Slider kecepatan di UI diterapkan SESUDAH sintesis dengan time-stretch
  (pedalboard), jadi nada suara tetap, tetapi kualitas menurun bila faktornya jauh dari 1.0.
- Keluaran 48 kHz; pipeline mastering me-resample sendiri.
- Teks yang diawali tanda kurung, mis. "(lebih cepat)Halo", dibaca model sebagai instruksi gaya.

Env: VOXCPM_MODEL (default openbmb/VoxCPM2), VOXCPM_CFG_VALUE (2.0), VOXCPM_TIMESTEPS (10),
     VOXCPM_LOAD_DENOISER (0/1, default 0).
"""
import json
import os
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf

from .base_tts import BaseTTSAdapter

DEFAULT_MODEL = "openbmb/VoxCPM2"
MIN_REFERENCE_S = 3.0
MAX_REFERENCE_S = 30.0  # README tidak menyebut batas; sama dengan batas umum Voice Vault.
SPEED_EPSILON = 0.01  # selisih dari 1.0 yang masih dianggap "tanpa perubahan"


class TTSEngineError(RuntimeError):
    """Kegagalan mesin TTS yang pesannya aman ditampilkan ke pengguna."""


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    try:
        return float(raw) if raw not in (None, "") else default
    except ValueError as exc:
        raise TTSEngineError(f"{name} harus berupa angka, bukan {raw!r}.") from exc


def _env_int(name: str, default: int) -> int:
    return int(_env_float(name, default))


class VoxCPMAdapter(BaseTTSAdapter):
    def __init__(self) -> None:
        self.model_id = os.getenv("VOXCPM_MODEL", DEFAULT_MODEL)
        self.cfg_value = _env_float("VOXCPM_CFG_VALUE", 2.0)
        self.timesteps = _env_int("VOXCPM_TIMESTEPS", 10)
        self.load_denoiser = os.getenv("VOXCPM_LOAD_DENOISER", "0").lower() in ("1", "true", "yes")
        self._model = None

    # ---------- util ----------
    @staticmethod
    def _check_reference(path: Path) -> float:
        if not path.is_file():
            raise TTSEngineError("Audio referensi tidak ditemukan.")
        try:
            info = sf.info(str(path))
        except Exception as exc:  # noqa: BLE001 - libsndfile melempar beragam tipe
            raise TTSEngineError("Audio referensi bukan WAV yang valid.") from exc
        if info.duration < MIN_REFERENCE_S:
            raise TTSEngineError(f"Audio referensi terlalu pendek (minimal {MIN_REFERENCE_S:g} detik).")
        if info.duration > MAX_REFERENCE_S:
            raise TTSEngineError(f"Audio referensi terlalu panjang (maksimal {MAX_REFERENCE_S:g} detik).")
        return float(info.duration)

    @staticmethod
    def _stretch(audio: np.ndarray, sample_rate: int, speed: float) -> np.ndarray:
        """speed > 1 = lebih cepat (durasi lebih pendek), nada tidak berubah."""
        try:
            from pedalboard import time_stretch  # impor malas: hanya perlu bila kecepatan != 1.0
        except ImportError as exc:
            raise TTSEngineError("Mengubah kecepatan butuh paket 'pedalboard' (pip install pedalboard).") from exc
        stretched = time_stretch(audio.astype(np.float32)[np.newaxis, :], float(sample_rate), stretch_factor=float(speed))
        return np.asarray(stretched, dtype=np.float32).reshape(-1)

    # ---------- kontrak BaseTTSAdapter ----------
    def load_model(self) -> None:
        if self._model is not None:
            return
        try:
            from voxcpm import VoxCPM  # impor malas: paket besar, hanya dibutuhkan mode real
        except ImportError as exc:
            raise TTSEngineError(
                "Paket 'voxcpm' belum terpasang. Jalankan: pip install -r requirements-voxcpm.txt "
                "(butuh Python 3.10-3.12 dan, untuk VoxCPM2, GPU NVIDIA dengan CUDA 12+)."
            ) from exc
        try:
            self._model = VoxCPM.from_pretrained(self.model_id, load_denoiser=self.load_denoiser)
        except Exception as exc:  # noqa: BLE001 - unduh/muat bobot bisa gagal dengan banyak cara
            raise TTSEngineError(f"Gagal memuat model {self.model_id}: {exc.__class__.__name__}: {exc}") from exc

    def extract_speaker_embedding(self, reference_audio_path: Path, output_embedding_path: Path) -> Path:
        """VoxCPM membaca audio + transkrip tiap permintaan; di sini hanya validasi dan berkas penanda."""
        duration = self._check_reference(Path(reference_audio_path))
        output_embedding_path = Path(output_embedding_path)
        output_embedding_path.parent.mkdir(parents=True, exist_ok=True)
        output_embedding_path.write_text(
            json.dumps({"engine": "voxcpm", "mode": "ultimate_cloning", "reference_duration_s": round(duration, 3)}),
            encoding="utf-8",
        )
        return output_embedding_path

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
        if not text.strip():
            raise TTSEngineError("Teks kosong.")
        if not (reference_text or "").strip():
            raise TTSEngineError("Transkrip referensi wajib diisi untuk kloning VoxCPM.")
        reference_audio_path = Path(reference_audio_path)
        self._check_reference(reference_audio_path)
        if self._model is None:
            self.load_model()

        ref = str(reference_audio_path.resolve())
        kwargs = dict(
            text=text,
            prompt_wav_path=ref,
            prompt_text=reference_text.strip(),
            reference_wav_path=ref,
            cfg_value=self.cfg_value,
            inference_timesteps=self.timesteps,
        )
        if seed is not None:
            kwargs["seed"] = int(seed)
        try:
            wav = self._model.generate(**kwargs)
        except Exception as exc:  # noqa: BLE001 - termasuk "CUDA out of memory"
            raise TTSEngineError(f"VoxCPM gagal: {exc.__class__.__name__}: {exc}") from exc

        audio = np.asarray(wav, dtype=np.float32).reshape(-1)
        if audio.size == 0 or not np.all(np.isfinite(audio)):
            raise TTSEngineError("VoxCPM menghasilkan audio kosong atau rusak.")
        try:
            sample_rate = int(self._model.tts_model.sample_rate)
        except AttributeError as exc:
            raise TTSEngineError("Sample rate keluaran VoxCPM tidak diketahui.") from exc

        if abs(float(speed) - 1.0) > SPEED_EPSILON:
            audio = self._stretch(audio, sample_rate, float(speed))

        output_wav_path = Path(output_wav_path)
        output_wav_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = output_wav_path.with_name(output_wav_path.name + ".part")
        try:
            sf.write(str(tmp), audio, sample_rate, subtype="PCM_16", format="WAV")
            tmp.replace(output_wav_path)  # atomik: worker/API tidak pernah melihat file setengah jadi
        finally:
            tmp.unlink(missing_ok=True)
        return output_wav_path
