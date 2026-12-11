"""
Kontrak job antara API Gateway (producer) dan TTS worker (consumer).

ANTREAN
    Redis *list* `queue:audio` (env QUEUE_AUDIO). Producer: LPUSH. Worker: BRPOP.

PAYLOAD (JSON string)
    {
      "job_id": "uuid",
      "type": "synthesize_block",
      "engine_type": "gpt_sovits",            # gpt_sovits | openvoice
      "text": "teks ternormalisasi",
      "reference_audio_path": "voice_samples/abc.wav",
      "reference_text": "transkrip referensi",
      "embedding_path": null,                 # atau path relatif
      "speed": 1.0,
      "seed": 42,
      "output_wav_path": "assets/audio/blk_ab12cd34ef56.wav"
    }
    Semua path RELATIF terhadap STORAGE_DIR. Worker menolak path yang keluar dari STORAGE_DIR.

STATUS JOB
    Redis *hash* `job:{job_id}`: status (queued|running|done|failed), duration_ms, error,
    updated_at (epoch detik). TTL 24 jam. Producer menulis `queued`; worker `running` -> `done`/`failed`.
"""
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_QUEUE_AUDIO = "queue:audio"
JOB_TYPE_SYNTHESIZE = "synthesize_block"
JOB_TTL_SECONDS = 24 * 60 * 60

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"

REQUIRED_FIELDS = (
    "job_id",
    "type",
    "engine_type",
    "text",
    "reference_audio_path",
    "reference_text",
    "speed",
    "seed",
    "output_wav_path",
)


class JobProtocolError(ValueError):
    """Payload job tidak valid."""


class PathOutsideStorageError(ValueError):
    """Path job keluar dari STORAGE_DIR."""


def queue_name() -> str:
    return os.getenv("QUEUE_AUDIO", DEFAULT_QUEUE_AUDIO)


def job_key(job_id: str) -> str:
    return f"job:{job_id}"


def parse_job(raw: Any) -> Dict[str, Any]:
    """Decode payload mentah (bytes/str). Raise JobProtocolError bila rusak / tidak lengkap."""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    try:
        job = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise JobProtocolError("JSON job rusak.") from exc
    if not isinstance(job, dict):
        raise JobProtocolError("Payload job harus berupa objek JSON.")
    missing = [f for f in REQUIRED_FIELDS if f not in job]
    if missing:
        raise JobProtocolError(f"Field job hilang: {', '.join(missing)}")
    return job


def resolve_storage_path(storage_dir: Path, rel: str) -> Path:
    """Gabungkan rel ke storage_dir; raise PathOutsideStorageError bila hasilnya keluar."""
    root = Path(storage_dir).resolve()
    candidate = (root / rel).resolve()
    if candidate != root and root not in candidate.parents:
        raise PathOutsideStorageError("path di luar STORAGE_DIR")
    return candidate


def set_status(redis_client, job_id: str, status: str, **fields: Any) -> None:
    mapping = {"status": status, "updated_at": str(int(time.time()))}
    for key, value in fields.items():
        mapping[key] = "" if value is None else str(value)
    key = job_key(job_id)
    redis_client.hset(key, mapping=mapping)
    redis_client.expire(key, JOB_TTL_SECONDS)


def enqueue_job(redis_client, payload: Dict[str, Any], queue: Optional[str] = None) -> None:
    """Helper producer (dipakai test & skrip uji; API Gateway menerapkan protokol yang sama)."""
    set_status(redis_client, payload["job_id"], STATUS_QUEUED)
    redis_client.lpush(queue or queue_name(), json.dumps(payload))
