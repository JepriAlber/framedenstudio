"""
Adapter GPT-SoVITS lewat server HTTP lokal (`api_v2.py`, default http://127.0.0.1:9880).

Kontrak yang dipakai (diverifikasi dari kode sumber GPT-SoVITS, bukan hanya README):
  GET  /tts?...  atau  POST /tts (JSON) -> 200 audio/wav | 400 {"message", "Exception"}
  GET  /set_gpt_weights?weights_path=...   /set_sovits_weights?weights_path=...
  text_lang / prompt_lang harus salah satu dari: auto, auto_yue, en, zh, ja, yue, ko, all_zh, all_ja,
  all_yue, all_ko. BAHASA INDONESIA ("id") TIDAK DIDUKUNG dan ditolak server; default di sini "en"
  (aksara Latin) dan HARUS dinilai dengan telinga (lihat scripts/smoke_test_real.py).
  Audio referensi wajib 3-10 detik (TTS.py melempar OSError di luar rentang itu).

Server dan worker harus berbagi filesystem: `ref_audio_path` yang dikirim adalah path absolut yang
dibaca oleh server GPT-SoVITS.
"""
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
import soundfile as sf

from .base_tts import BaseTTSAdapter

SUPPORTED_LANGS = {"auto", "auto_yue", "en", "zh", "ja", "yue", "ko", "all_zh", "all_ja", "all_yue", "all_ko"}
MIN_REFERENCE_S = 3.0
MAX_REFERENCE_S = 10.0
LONG_TEXT_WARN_CHARS = 150
# Manusia tidak bicara lebih cepat dari ~40 karakter/detik; durasi di bawah itu berarti hasil rusak
# (mis. server crash lalu mengembalikan WAV senyap 1 detik, yang pernah terjadi di Windows).
MAX_CHARS_PER_SECOND = 40.0
SILENCE_PEAK = 1e-4


class TTSEngineError(RuntimeError):
    """Kegagalan engine TTS dengan pesan yang bisa langsung ditampilkan pengguna."""


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else default


class GPTSoVITSAdapter(BaseTTSAdapter):
    def __init__(
        self,
        base_url: Optional[str] = None,
        text_lang: Optional[str] = None,
        timeout_s: Optional[float] = None,
        client: Optional[httpx.Client] = None,
    ):
        self.base_url = (base_url or os.getenv("GPTSOVITS_URL", "http://127.0.0.1:9880")).rstrip("/")
        self.text_lang = (text_lang or os.getenv("GPTSOVITS_TEXT_LANG", "en")).lower()
        if self.text_lang not in SUPPORTED_LANGS:
            raise ValueError(
                f"GPTSOVITS_TEXT_LANG={self.text_lang!r} tidak didukung GPT-SoVITS. "
                f"Pilihan: {', '.join(sorted(SUPPORTED_LANGS))} (Bahasa Indonesia 'id' tidak ada)."
            )
        self.timeout_s = timeout_s if timeout_s is not None else _env_float("GPTSOVITS_TIMEOUT_S", 60.0)
        # Parameter inferensi dari env, bukan hard-code.
        self.top_k = _env_int("GPTSOVITS_TOP_K", 15)
        self.top_p = _env_float("GPTSOVITS_TOP_P", 1.0)
        self.temperature = _env_float("GPTSOVITS_TEMPERATURE", 1.0)
        self._client = client or httpx.Client(timeout=httpx.Timeout(self.timeout_s, connect=5.0))

    # ---------- util ----------
    def _get_json_error(self, response: httpx.Response) -> str:
        try:
            body: Dict[str, Any] = response.json()
        except ValueError:
            return response.text[:300] or f"HTTP {response.status_code}"
        message = body.get("message", "")
        detail = body.get("Exception", "")
        return f"{message}: {detail}" if detail else (message or f"HTTP {response.status_code}")

    @staticmethod
    def _check_reference(path: Path) -> float:
        try:
            duration = float(sf.info(str(path)).duration)
        except Exception as exc:
            raise TTSEngineError(f"Audio referensi tidak bisa dibaca: {exc.__class__.__name__}") from exc
        if not MIN_REFERENCE_S <= duration <= MAX_REFERENCE_S:
            raise TTSEngineError(
                f"Audio referensi {duration:.1f} detik; GPT-SoVITS mensyaratkan {MIN_REFERENCE_S:g}-{MAX_REFERENCE_S:g} detik."
            )
        return duration

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            return self._client.request(method, f"{self.base_url}{path}", **kwargs)
        except httpx.ConnectError as exc:
            raise TTSEngineError(
                f"Server GPT-SoVITS tidak terjangkau di {self.base_url}. Jalankan api_v2.py terlebih dahulu."
            ) from exc
        except httpx.TimeoutException as exc:
            raise TTSEngineError(f"GPT-SoVITS melebihi batas waktu {self.timeout_s:g} detik.") from exc
        except httpx.HTTPError as exc:
            raise TTSEngineError(f"Gagal menghubungi GPT-SoVITS: {exc.__class__.__name__}") from exc

    # ---------- kontrak BaseTTSAdapter ----------
    def load_model(self) -> None:
        """
        Model dimuat oleh server GPT-SoVITS itu sendiri. Di sini: pastikan server hidup (jawaban HTTP
        apa pun, termasuk 400 untuk /tts tanpa parameter, berarti hidup) dan, bila env bobot hasil
        fine-tuning diisi, pasang bobotnya.
        """
        self._request("GET", "/tts")
        for env_name, endpoint in (
            ("GPTSOVITS_GPT_WEIGHTS", "/set_gpt_weights"),
            ("GPTSOVITS_SOVITS_WEIGHTS", "/set_sovits_weights"),
        ):
            weights = os.getenv(env_name)
            if not weights:
                continue
            resp = self._request("GET", endpoint, params={"weights_path": weights})
            if resp.status_code != 200:
                raise TTSEngineError(f"Gagal memasang bobot ({env_name}): {self._get_json_error(resp)}")

    def extract_speaker_embedding(self, reference_audio_path: Path, output_embedding_path: Path) -> Path:
        """
        GPT-SoVITS zero-shot tidak memakai embedding terpisah; ia membaca audio + transkrip referensi
        setiap permintaan. Yang dilakukan di sini: memvalidasi referensi dan menulis berkas penanda
        (JSON) agar kontrak `embedding_path` tetap terpenuhi.
        """
        reference_audio_path = Path(reference_audio_path)
        duration = self._check_reference(reference_audio_path)
        output_embedding_path = Path(output_embedding_path)
        output_embedding_path.parent.mkdir(parents=True, exist_ok=True)
        output_embedding_path.write_text(
            json.dumps({"engine": "gpt_sovits", "mode": "zero_shot", "reference_duration_s": round(duration, 3)}),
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
        reference_audio_path = Path(reference_audio_path)
        self._check_reference(reference_audio_path)  # pesan jelas, bukan OSError berbahasa Mandarin dari server

        payload = {
            "text": text,
            "text_lang": self.text_lang,
            "ref_audio_path": str(reference_audio_path.resolve()),
            "prompt_text": reference_text,
            "prompt_lang": self.text_lang,
            "top_k": self.top_k,
            "top_p": self.top_p,
            "temperature": self.temperature,
            "speed_factor": float(speed),
            "seed": int(seed) if seed is not None else -1,  # -1 = acak (default server)
            "media_type": "wav",
            "streaming_mode": False,
        }
        resp = self._request("POST", "/tts", json=payload)
        if resp.status_code != 200:
            raise TTSEngineError(f"GPT-SoVITS gagal: {self._get_json_error(resp)}")

        output_wav_path = Path(output_wav_path)
        output_wav_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = output_wav_path.with_name(output_wav_path.name + ".part")
        try:
            tmp.write_bytes(resp.content)
            try:
                info = sf.info(str(tmp))
            except Exception as exc:
                raise TTSEngineError("GPT-SoVITS mengembalikan data yang bukan audio WAV valid.") from exc
            if info.duration <= 0:
                raise TTSEngineError("GPT-SoVITS mengembalikan audio kosong.")
            min_expected = len(text.strip()) / MAX_CHARS_PER_SECOND / max(float(speed), 0.1)
            if info.duration < min_expected:
                raise TTSEngineError(
                    f"Audio hasil terlalu pendek ({info.duration:.1f} detik) untuk {len(text.strip())} karakter; "
                    "kemungkinan server GPT-SoVITS bermasalah. Cek log server."
                )
            data, _ = sf.read(str(tmp), dtype="float32")
            if float(abs(data).max()) < SILENCE_PEAK:
                raise TTSEngineError("GPT-SoVITS mengembalikan audio senyap. Cek log server.")
            tmp.replace(output_wav_path)  # tulis penuh dulu; tidak ada file parsial di lokasi final
        finally:
            tmp.unlink(missing_ok=True)
        return output_wav_path
