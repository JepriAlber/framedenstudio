"""
Sisi PRODUCER dari kontrak job TTS (lihat workers/tts-engine/job_protocol.py; API Gateway
tidak boleh mengimpor kode worker, jadi protokolnya diterapkan ulang di sini).

  antrean  : Redis list  `queue:audio` (env QUEUE_AUDIO)  -> producer LPUSH
  status   : Redis hash  `job:{job_id}` {status, duration_ms, error, updated_at, ...}
  semua path di payload RELATIF terhadap STORAGE_DIR

Field tambahan di hash `job:{job_id}` (block_id, audio_hash, ...) ditulis producer agar finalisasi
di API tahu blok/hash mana yang dirender; worker hanya menimpa field miliknya.
"""
import json
import os
import time
from typing import Any, Dict, Optional

import redis

DEFAULT_QUEUE_AUDIO = "queue:audio"
JOB_TYPE_SYNTHESIZE = "synthesize_block"
JOB_TTL_SECONDS = 24 * 60 * 60

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
ACTIVE_STATUSES = (STATUS_QUEUED, STATUS_RUNNING)

_client: Optional[redis.Redis] = None


def queue_name() -> str:
    return os.getenv("QUEUE_AUDIO", DEFAULT_QUEUE_AUDIO)


def get_redis() -> redis.Redis:
    """Dependency FastAPI (bisa diganti di test). Koneksi dibuat malas."""
    global _client
    if _client is None:
        _client = redis.Redis.from_url(
            os.getenv("REDIS_URL", "redis://localhost:6379/0"),
            decode_responses=True,
            protocol=2,
            socket_timeout=5,
            socket_connect_timeout=2,
        )
    return _client


def job_key(job_id: str) -> str:
    return f"job:{job_id}"


def inflight_key(block_id: str, audio_hash: str) -> str:
    """Menunjuk job terakhir untuk (blok, hash) tertentu; dipakai agar tidak enqueue ganda."""
    return f"synth:{block_id}:{audio_hash}"


def enqueue_synthesis(r: redis.Redis, payload: Dict[str, Any], meta: Dict[str, Any]) -> None:
    """Tulis status `queued` + meta lebih dulu, baru LPUSH (worker tidak pernah melihat job tanpa status)."""
    job_id = payload["job_id"]
    mapping = {"status": STATUS_QUEUED, "updated_at": str(int(time.time()))}
    mapping.update({k: "" if v is None else str(v) for k, v in meta.items()})
    r.hset(job_key(job_id), mapping=mapping)
    r.expire(job_key(job_id), JOB_TTL_SECONDS)
    r.set(inflight_key(meta["block_id"], meta["audio_hash"]), job_id, ex=JOB_TTL_SECONDS)
    r.lpush(queue_name(), json.dumps(payload))


def get_job(r: redis.Redis, job_id: str) -> Optional[Dict[str, str]]:
    data = r.hgetall(job_key(job_id))
    return data or None


def latest_job_for(r: redis.Redis, block_id: str, audio_hash: str) -> Optional[Dict[str, str]]:
    """Job terakhir untuk (blok, hash), lengkap dengan job_id; None bila tidak ada/kedaluwarsa."""
    job_id = r.get(inflight_key(block_id, audio_hash))
    if not job_id:
        return None
    job = get_job(r, job_id)
    if job is None:
        return None
    job["job_id"] = job_id
    return job
