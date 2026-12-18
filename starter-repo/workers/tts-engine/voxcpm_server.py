"""
Server HTTP VoxCPM2 untuk mesin GPU. Aplikasi tetap di laptop; worker di laptop memanggil server ini
lewat `VoxCPMRemoteAdapter` (VOXCPM_REMOTE_URL). Model dijalankan di mesin ini, tidak ada layanan pihak ketiga.

Keamanan (server ini menerima rekaman suara pribadi, jadi tidak boleh terbuka tanpa kunci):
- VOXCPM_SERVER_TOKEN WAJIB diisi (min. 16 karakter); tanpa itu server menolak start.
- Default hanya mendengarkan 127.0.0.1. Untuk dijangkau laptop, set VOXCPM_SERVER_HOST ke alamat jaringan
  PRIBADI (mis. IP Tailscale), jangan ke internet publik. Lalu lintas HTTP biasa tidak terenkripsi,
  jadi pakai jaringan terenkripsi seperti Tailscale/VPN atau taruh di belakang HTTPS.

Jalankan:
  set VOXCPM_SERVER_TOKEN=<acak panjang>      (python -c "import secrets; print(secrets.token_urlsafe(32))")
  set VOXCPM_SERVER_HOST=100.x.y.z            (opsional; default 127.0.0.1)
  python voxcpm_server.py                     (port default 9890, VOXCPM_SERVER_PORT)

API:
  GET  /health        -> {"status": "ok", "model": ..., "loaded": bool}   (tanpa token, tanpa data sensitif)
  POST /synthesize    -> audio/wav   (header Authorization: Bearer <token>; multipart: text, reference_text,
                                      speed, seed(opsional), file=WAV referensi)
"""
import hmac
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Optional

import soundfile as sf
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import Response

from adapters.base_tts import BaseTTSAdapter
from adapters.voxcpm import TTSEngineError, VoxCPMAdapter

log = logging.getLogger("voxcpm_server")

MIN_TOKEN_LEN = 16
MAX_REFERENCE_BYTES = 25 * 1024 * 1024  # WAV 30 dtk 48 kHz stereo float32 ~ 11 MB
MAX_TEXT_CHARS = 2000
MAX_REFERENCE_TEXT_CHARS = 1000
_CHUNK = 1024 * 1024


def create_app(adapter: BaseTTSAdapter, token: str, model_name: str = "") -> FastAPI:
    if len(token or "") < MIN_TOKEN_LEN:
        raise ValueError(f"VOXCPM_SERVER_TOKEN wajib diisi dan minimal {MIN_TOKEN_LEN} karakter.")
    app = FastAPI(title="VoxCPM server", docs_url=None, redoc_url=None, openapi_url=None)
    gpu_lock = threading.Lock()  # satu sintesis pada satu waktu: mencegah CUDA OOM akibat permintaan paralel

    def require_token(authorization: Optional[str] = Header(default=None)) -> None:
        scheme, _, supplied = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(supplied.strip().encode(), token.encode()):
            raise HTTPException(status_code=401, detail="Token tidak valid.", headers={"WWW-Authenticate": "Bearer"})

    @app.get("/health")
    def health():
        return {"status": "ok", "model": model_name, "loaded": getattr(adapter, "_model", True) is not None}

    @app.post("/synthesize", dependencies=[Depends(require_token)])
    def synthesize(
        text: str = Form(...),
        reference_text: str = Form(...),
        speed: float = Form(1.0),
        seed: Optional[int] = Form(None),
        file: UploadFile = File(...),
    ):
        if not text.strip() or len(text) > MAX_TEXT_CHARS:
            raise HTTPException(status_code=422, detail=f"Teks harus 1-{MAX_TEXT_CHARS} karakter.")
        if not reference_text.strip() or len(reference_text) > MAX_REFERENCE_TEXT_CHARS:
            raise HTTPException(status_code=422, detail=f"Transkrip referensi harus 1-{MAX_REFERENCE_TEXT_CHARS} karakter.")
        if not 0.5 <= speed <= 2.0:
            raise HTTPException(status_code=422, detail="speed harus antara 0.5 dan 2.0.")

        with tempfile.TemporaryDirectory(prefix="voxcpm_") as tmp:
            ref_path, out_path = Path(tmp) / "ref.wav", Path(tmp) / "out.wav"
            size = 0
            with open(ref_path, "wb") as fh:
                while chunk := file.file.read(_CHUNK):
                    size += len(chunk)
                    if size > MAX_REFERENCE_BYTES:
                        raise HTTPException(status_code=413, detail="Rekaman referensi terlalu besar.")
                    fh.write(chunk)
            try:
                with gpu_lock:
                    adapter.synthesize(text, ref_path, reference_text, out_path, speed=speed, seed=seed)
                data = out_path.read_bytes()
                sf.info(str(out_path))  # pastikan benar-benar WAV sebelum dikirim
            except TTSEngineError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except HTTPException:
                raise
            except Exception:  # noqa: BLE001 - jangan bocorkan detail internal ke klien
                log.exception("sintesis gagal tak terduga")
                raise HTTPException(status_code=500, detail="Kesalahan internal server TTS. Cek log server.") from None
        return Response(content=data, media_type="audio/wav")

    return app


def main() -> None:  # pragma: no cover - proses server
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    token = os.getenv("VOXCPM_SERVER_TOKEN", "")
    if len(token) < MIN_TOKEN_LEN:
        raise SystemExit(
            f"VOXCPM_SERVER_TOKEN wajib diisi (minimal {MIN_TOKEN_LEN} karakter). "
            'Buat dengan: python -c "import secrets; print(secrets.token_urlsafe(32))"'
        )
    adapter = VoxCPMAdapter()
    log.info("Memuat model %s ...", adapter.model_id)
    adapter.load_model()
    host = os.getenv("VOXCPM_SERVER_HOST", "127.0.0.1")
    port = int(os.getenv("VOXCPM_SERVER_PORT", "9890"))
    log.info("Server siap di http://%s:%d", host, port)
    uvicorn.run(create_app(adapter, token, adapter.model_id), host=host, port=port)


if __name__ == "__main__":
    main()
