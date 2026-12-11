import uuid
from dataclasses import dataclass
from typing import Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import queue as q
from app.core.block_service import ordered_blocks, recompute_block
from app.core.config import resolve_storage_path
from app.models.database import MediaAsset, Project, SceneBlock, VoiceProfile


# ---------- cache ----------
def _asset_file_exists(asset: MediaAsset) -> bool:
    try:
        return resolve_storage_path(asset.file_path).is_file()
    except ValueError:
        return False


def find_cached_asset(db: Session, project_id: str, audio_hash: str) -> Optional[MediaAsset]:
    """
    Cache hit = aset audio proyek yang sama dengan `audio_hash` identik DAN file-nya masih ada.
    Lintas blok: blok lain dengan teks/suara/speed/seed sama memakai aset yang sama.
    """
    candidates = (
        db.query(MediaAsset)
        .filter(
            MediaAsset.project_id == project_id,
            MediaAsset.asset_type == "audio",
            MediaAsset.metadata_json["audio_hash"].as_string() == audio_hash,
        )
        .order_by(MediaAsset.created_at.desc())
        .all()
    )
    return next((a for a in candidates if _asset_file_exists(a)), None)


def is_block_ready(db: Session, block: SceneBlock) -> bool:
    """Siap = audio aktif ada, file-nya ada, dan hash aset == hash blok terkini."""
    if not block.active_audio_id:
        return False
    asset = db.get(MediaAsset, block.active_audio_id)
    return bool(
        asset
        and (asset.metadata_json or {}).get("audio_hash") == block.audio_hash
        and _asset_file_exists(asset)
    )


# ---------- voice ----------
def resolve_voice(db: Session, block: SceneBlock, project: Project) -> VoiceProfile:
    voice_id = block.voice_profile_id or project.default_voice_id
    if not voice_id:
        raise HTTPException(status_code=422, detail="Proyek belum memiliki profil suara.")
    voice = db.get(VoiceProfile, voice_id)
    if voice is None:
        raise HTTPException(status_code=422, detail="Profil suara tidak ditemukan.")
    return voice


# ---------- perencanaan & eksekusi ----------
@dataclass
class Plan:
    block: SceneBlock
    action: str  # "cached" | "inflight" | "render"
    asset: Optional[MediaAsset] = None
    job_id: Optional[str] = None
    voice: Optional[VoiceProfile] = None


def plan_block(db: Session, r, block: SceneBlock, project: Project, force: bool) -> Plan:
    # Selalu hitung ulang hash sebelum cek cache, agar tidak basi.
    recompute_block(block, project)

    if not force:
        cached = find_cached_asset(db, project.id, block.audio_hash)
        if cached:
            return Plan(block, "cached", asset=cached)
        latest = q.latest_job_for(r, block.id, block.audio_hash)
        if latest and latest.get("status") in q.ACTIVE_STATUSES:
            return Plan(block, "inflight", job_id=latest["job_id"])

    return Plan(block, "render", voice=resolve_voice(db, block, project))


def execute_plan(r, plan: Plan, project: Project) -> Plan:
    """Terapkan rencana. 'render' -> enqueue job baru. Mengembalikan plan dengan job_id terisi."""
    if plan.action != "render":
        return plan
    block, voice = plan.block, plan.voice
    job_id = str(uuid.uuid4())
    output_rel = f"assets/audio/{block.id}_{block.audio_hash[:12]}.wav"
    speed = block.speech_speed if block.speech_speed is not None else 1.0

    payload = {
        "job_id": job_id,
        "type": q.JOB_TYPE_SYNTHESIZE,
        "engine_type": voice.engine_type,
        "text": block.normalized_text,
        "reference_audio_path": voice.reference_audio_path,
        "reference_text": voice.reference_text,
        "embedding_path": voice.embedding_path,
        "speed": speed,
        "seed": project.global_seed,
        "output_wav_path": output_rel,
    }
    meta = {
        "block_id": block.id,
        "project_id": project.id,
        "audio_hash": block.audio_hash,
        "voice_id": voice.id,
        "speed": speed,
        "seed": project.global_seed,
        "output_wav_path": output_rel,
    }
    q.enqueue_synthesis(r, payload, meta)
    plan.job_id = job_id
    return plan


def request_block_synthesis(db: Session, r, block: SceneBlock, project: Project, force: bool = False) -> Plan:
    plan = plan_block(db, r, block, project, force)
    if plan.action == "cached":
        block.active_audio_id = plan.asset.id
    db.commit()  # simpan hash yang dihitung ulang + active_audio_id (sebelum enqueue)
    return execute_plan(r, plan, project)


def request_project_synthesis(db: Session, r, project: Project) -> Dict:
    """Rencanakan SEMUA blok dulu (validasi menyeluruh), baru enqueue: tidak ada enqueue parsial bila gagal."""
    blocks = ordered_blocks(db, project.id)
    plans: List[Plan] = [plan_block(db, r, b, project, force=False) for b in blocks]
    for plan in plans:
        if plan.action == "cached":
            plan.block.active_audio_id = plan.asset.id
    db.commit()

    jobs, cached, queued, in_progress = [], 0, 0, 0
    for plan in plans:
        if plan.action == "cached":
            cached += 1
            continue
        execute_plan(r, plan, project)
        if plan.action == "inflight":
            in_progress += 1
        else:
            queued += 1
        jobs.append({"block_id": plan.block.id, "job_id": plan.job_id})
    return {"cached": cached, "queued": queued, "in_progress": in_progress, "jobs": jobs}


# ---------- finalisasi job ----------
def finalize_job(db: Session, job_id: str, job: Dict[str, str]) -> Optional[MediaAsset]:
    """
    Idempoten: job `done` -> satu MediaAsset (dicari lewat metadata.job_id). Aset menjadi `active_audio_id`
    blok HANYA jika hash blok saat ini masih sama (hasil basi tidak menimpa edit terbaru).
    """
    asset = (
        db.query(MediaAsset)
        .filter(MediaAsset.metadata_json["job_id"].as_string() == job_id)
        .first()
    )
    if asset is None:
        output_rel = job.get("output_wav_path", "")
        try:
            exists = resolve_storage_path(output_rel).is_file()
        except ValueError:
            exists = False
        if not exists:
            return None
        duration = job.get("duration_ms")
        asset = MediaAsset(
            project_id=job["project_id"],
            block_id=job["block_id"],
            asset_type="audio",
            file_path=output_rel,
            duration_ms=int(duration) if duration else None,
            metadata_json={
                "job_id": job_id,
                "audio_hash": job["audio_hash"],
                "speed": float(job.get("speed") or 1.0),
                "seed": int(job.get("seed") or 0),
                "voice_id": job.get("voice_id"),
            },
        )
        db.add(asset)
        db.flush()

    block = db.get(SceneBlock, job["block_id"])
    if block is not None and block.audio_hash == job["audio_hash"]:
        block.active_audio_id = asset.id
    db.commit()
    db.refresh(asset)
    return asset
