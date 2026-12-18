"""
Adapter VoxCPM jarak jauh: worker di laptop memanggil `voxcpm_server.py` yang berjalan di mesin GPU.

Rekaman referensi dikirim ke server itu pada setiap permintaan (server tidak berbagi filesystem dengan
laptop), jadi gunakan hanya mesin milik sendiri lewat jaringan terenkripsi (Tailscale/VPN/HTTPS).

Env: VOXCPM_REMOTE_URL (mis. http://100.x.y.z:9890), VOXCPM_REMOTE_TOKEN (sama dengan VOXCPM_SERVER_TOKEN
di server), VOXCPM_REMOTE_TIMEOUT_S (default 300; permintaan pertama bisa lama).
"""
import os
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
import numpy as np
import soundfile as sf

from .base_tts import BaseTTSAdapter
from .voxcpm import TTSEngineError, VoxCPMAdapter

SILENCE_PEAK = 1e-4


class VoxCPMRemoteAdapter(BaseTTSAdapter):
    def __init__(
        self,
        base_url: Optional[str] = None,
        token: Optional[str] = None,
        timeout_s: Optional[float] = None,
        client: Optional[httpx.Client] = None,
    ):
        self.base_url = (base_url or os.getenv("VOXCPM_REMOTE_URL", "")).rstrip("/")
        parsed = urlparse(self.base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise TTSEngineError("VOXCPM_REMOTE_URL harus berupa URL lengkap, mis. http://100.x.y.z:9890")
        self._token = token or os.getenv("VOXCPM_REMOTE_TOKEN", "")
        if not self._token:
            raise TTSEngineError("VOXCPM_REMOTE_TOKEN wajib diisi (sama dengan VOXCPM_SERVER_TOKEN di server).")
        raw_timeout = os.getenv("VOXCPM_REMOTE_TIMEOUT_S")
        self.timeout_s = timeout_s if timeout_s is not None else (float(raw_timeout) if raw_timeout else 300.0)
        self._client = client or httpx.Client(timeout=httpx.Timeout(self.timeout_s, connect=5.0))

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            return self._client.request(method, f"{self.base_url}{path}", **kwargs)
        except httpx.ConnectError as exc:
            raise TTSEngineError(f"Server VoxCPM tidak terjangkau di {self.base_url}. Pastikan voxcpm_server.py berjalan.") from exc
        except httpx.TimeoutException as exc:
            raise TTSEngineError(f"Server VoxCPM melebihi batas waktu {self.timeout_s:g} detik.") from exc
        except httpx.HTTPError as exc:
            raise TTSEngineError(f"Gagal menghubungi server VoxCPM: {exc.__class__.__name__}") from exc

    @staticmethod
    def _detail(resp: httpx.Response) -> str:
        try:
            detail = resp.json().get("detail")
            if isinstance(detail, str) and detail:
                return detail
        except ValueError:
            pass
        return f"HTTP {resp.status_code}"

    # ---------- kontrak BaseTTSAdapter ----------
    def load_model(self) -> None:
        """Model dimuat server; di sini hanya memastikan server hidup."""
        resp = self._request("GET", "/health", timeout=10.0)
        if resp.status_code != 200:
            raise TTSEngineError(f"Server VoxCPM menjawab {self._detail(resp)}.")

    def extract_speaker_embedding(self, reference_audio_path: Path, output_embedding_path: Path) -> Path:
        # Tidak ada embedding terpisah (zero-shot); pemeriksaan referensi dan berkas penanda sama dengan versi lokal.
        return VoxCPMAdapter().extract_speaker_embedding(reference_audio_path, output_embedding_path)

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
        VoxCPMAdapter._check_reference(reference_audio_path)  # gagal cepat sebelum mengirim lewat jaringan

        data = {"text": text, "reference_text": reference_text.strip(), "speed": str(float(speed))}
        if seed is not None:
            data["seed"] = str(int(seed))
        with open(reference_audio_path, "rb") as fh:
            resp = self._request(
                "POST",
                "/synthesize",
                data=data,
                files={"file": ("reference.wav", fh, "audio/wav")},
                headers={"Authorization": f"Bearer {self._token}"},
            )
        if resp.status_code == 401:
            raise TTSEngineError("Server VoxCPM menolak token. Periksa VOXCPM_REMOTE_TOKEN.")
        if resp.status_code != 200:
            raise TTSEngineError(f"Server VoxCPM gagal: {self._detail(resp)}")

        output_wav_path = Path(output_wav_path)
        output_wav_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = output_wav_path.with_name(output_wav_path.name + ".part")
        try:
            tmp.write_bytes(resp.content)
            try:
                info = sf.info(str(tmp))
            except Exception as exc:  # noqa: BLE001
                raise TTSEngineError("Server VoxCPM mengembalikan data yang bukan audio WAV valid.") from exc
            if info.duration <= 0:
                raise TTSEngineError("Server VoxCPM mengembalikan audio kosong.")
            audio, _ = sf.read(str(tmp), dtype="float32")
            if not np.all(np.isfinite(audio)) or float(np.abs(audio).max()) < SILENCE_PEAK:
                raise TTSEngineError("Server VoxCPM mengembalikan audio senyap atau rusak. Cek log server.")
            tmp.replace(output_wav_path)  # atomik
        finally:
            tmp.unlink(missing_ok=True)
        return output_wav_path
