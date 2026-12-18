"""
TTS worker: mengambil job dari Redis `queue:audio` dan memanggil BaseTTSAdapter.
Job diproses SATU per satu (aman untuk VRAM, QA-07). Kontrak: lihat job_protocol.py.

Jalankan:  python worker.py
Env: REDIS_URL, QUEUE_AUDIO, STORAGE_DIR, TTS_BACKEND (mock|real)
"""
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Callable, Optional

import redis
import soundfile as sf

from adapters.base_tts import BaseTTSAdapter
from job_protocol import (
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_RUNNING,
    JobProtocolError,
    PathOutsideStorageError,
    parse_job,
    queue_name,
    resolve_storage_path,
    set_status,
)

log = logging.getLogger("tts-worker")

BRPOP_TIMEOUT_S = 5
SOCKET_TIMEOUT_MARGIN_S = 30

AdapterProvider = Callable[[str], BaseTTSAdapter]


def storage_dir() -> Path:
    return Path(os.getenv("STORAGE_DIR", "./storage")).resolve()


def _free_gpu_cache() -> None:
    """Lepas cache CUDA bila torch SUDAH dimuat adapter (jangan impor torch hanya untuk ini)."""
    torch = sys.modules.get("torch")
    if torch is None:
        return
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # pragma: no cover - bergantung pada driver
        log.exception("Gagal mengosongkan cache CUDA")


def _run_job(redis_client, job: dict, adapter_provider: AdapterProvider, root: Path) -> None:
    job_id = job["job_id"]
    set_status(redis_client, job_id, STATUS_RUNNING)
    try:
        reference = resolve_storage_path(root, job["reference_audio_path"])
        output = resolve_storage_path(root, job["output_wav_path"])
        embedding = job.get("embedding_path")
        embedding_path = resolve_storage_path(root, embedding) if embedding else None

        adapter = adapter_provider(job["engine_type"])
        result_path = adapter.synthesize(
            text=job["text"],
            reference_audio_path=reference,
            reference_text=job["reference_text"],
            output_wav_path=output,
            speed=float(job["speed"]),
            embedding_path=embedding_path,
            seed=job.get("seed"),
        )
        duration_ms = int(round(sf.info(str(result_path)).duration * 1000))
        set_status(redis_client, job_id, STATUS_DONE, duration_ms=duration_ms, error="")
        log.info("job %s selesai (%d ms)", job_id, duration_ms)
    except PathOutsideStorageError as exc:
        set_status(redis_client, job_id, STATUS_FAILED, error=str(exc))
        log.warning("job %s ditolak: %s", job_id, exc)
    except Exception as exc:  # worker tidak boleh mati karena satu job
        set_status(redis_client, job_id, STATUS_FAILED, error=str(exc) or exc.__class__.__name__)
        log.exception("job %s gagal", job_id)
    finally:
        _free_gpu_cache()


def process_one(
    redis_client,
    adapter_provider: AdapterProvider,
    timeout: int = BRPOP_TIMEOUT_S,
    queue: Optional[str] = None,
    root: Optional[Path] = None,
) -> bool:
    """
    Ambil dan proses satu job. True bila ada item yang diambil dari antrean (berhasil, gagal,
    maupun dibuang karena rusak); False bila antrean kosong sampai timeout.
    """
    popped = redis_client.brpop(queue or queue_name(), timeout=timeout)
    if popped is None:
        return False
    _, raw = popped

    try:
        job = parse_job(raw)
    except JobProtocolError as exc:
        log.error("job dilewati: %s", exc)
        return True

    _run_job(redis_client, job, adapter_provider, root or storage_dir())
    return True


def make_redis_client(url: str, brpop_timeout: int = BRPOP_TIMEOUT_S):
    """
    Klien Redis untuk worker. `socket_timeout` WAJIB lebih longgar dari timeout BRPOP:
    dengan default redis-py, BRPOP idle berbatas waktu sama dengan batas baca socket sehingga klien
    kalah berlomba dan melempar TimeoutError (job yang tiba tepat saat itu bisa hilang).
    protocol=2 agar kompatibel dengan Redis lama (tanpa RESP3) tanpa peringatan.
    """
    return redis.Redis.from_url(url, socket_timeout=brpop_timeout + SOCKET_TIMEOUT_MARGIN_S, protocol=2)


WORKER_INFO_KEY = "worker:tts:info"
WORKER_INFO_TTL_S = 30  # lebih besar dari BRPOP_TIMEOUT_S: worker yang mati/berhenti otomatis tampak offline


def worker_backend() -> str:
    """'mock' (nada sinus uji) atau 'real' (suara kloning sungguhan)."""
    return os.getenv("TTS_BACKEND", "mock").lower()


def announce(client) -> None:
    """Catat mode worker di Redis supaya API/UI bisa memperingatkan pengguna. Kegagalan di sini tidak boleh mematikan worker."""
    try:
        client.set(WORKER_INFO_KEY, json.dumps({"backend": worker_backend(), "queue": queue_name()}), ex=WORKER_INFO_TTL_S)
    except redis.exceptions.RedisError:
        pass


def run_loop(
    client,
    adapter_provider: AdapterProvider,
    should_stop: Callable[[], bool] = lambda: False,
    timeout: int = BRPOP_TIMEOUT_S,
    backoff_s: float = 2.0,
) -> None:
    """Loop utama. Error Redis (putus/timeout) dicatat lalu dicoba lagi; worker tidak mati."""
    while not should_stop():
        announce(client)
        try:
            process_one(client, adapter_provider, timeout=timeout)
        except redis.exceptions.RedisError as exc:
            log.error("Redis bermasalah (%s); coba lagi dalam %.1f detik", exc.__class__.__name__, backoff_s)
            time.sleep(backoff_s)


def main() -> None:  # pragma: no cover - loop proses
    from adapters.registry import get_adapter

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    client = make_redis_client(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    log.info("TTS worker mulai. antrean=%s storage=%s", queue_name(), storage_dir())
    try:
        run_loop(client, get_adapter)
    except KeyboardInterrupt:
        log.info("TTS worker berhenti.")


if __name__ == "__main__":  # pragma: no cover
    main()
