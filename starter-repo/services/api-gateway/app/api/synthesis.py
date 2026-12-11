from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.deps import get_block_or_404, get_db, get_project_or_404
from app.core import queue as q
from app.core import synthesis_service as svc
from app.core.block_service import ordered_blocks, recompute_block
from app.models.database import MediaAsset, Project
from app.schemas import (
    BlockSynthesisState,
    JobOut,
    SynthesisStatus,
    SynthesizeAllResult,
    SynthesizeResult,
)

router = APIRouter(prefix="/api/v1", tags=["synthesis"])


@router.post("/blocks/{block_id}/synthesize-audio", response_model=SynthesizeResult)
def synthesize_block(
    block_id: str,
    response: Response,
    force: bool = False,
    db: Session = Depends(get_db),
    r=Depends(q.get_redis),
):
    block = get_block_or_404(db, block_id)
    project = db.get(Project, block.project_id)
    plan = svc.request_block_synthesis(db, r, block, project, force=force)

    if plan.action == "cached":
        return SynthesizeResult(status="cached", asset_id=plan.asset.id)
    response.status_code = 202
    if plan.action == "inflight":
        return SynthesizeResult(status="running", job_id=plan.job_id)
    return SynthesizeResult(status="queued", job_id=plan.job_id)


@router.post("/projects/{project_id}/synthesize-all", response_model=SynthesizeAllResult)
def synthesize_all(project_id: str, db: Session = Depends(get_db), r=Depends(q.get_redis)):
    project = get_project_or_404(db, project_id)
    return svc.request_project_synthesis(db, r, project)


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job_status(job_id: str, db: Session = Depends(get_db), r=Depends(q.get_redis)):
    job = q.get_job(r, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan atau sudah kedaluwarsa.")

    status = job.get("status", q.STATUS_QUEUED)
    asset_id, error = None, job.get("error") or None
    if status == q.STATUS_DONE:
        asset = svc.finalize_job(db, job_id, job)
        if asset is None:
            status, error = q.STATUS_FAILED, "File audio hasil tidak ditemukan."
        else:
            asset_id = asset.id
    duration = job.get("duration_ms")
    return JobOut(
        job_id=job_id,
        status=status,
        block_id=job.get("block_id") or None,
        asset_id=asset_id,
        duration_ms=int(duration) if duration else None,
        error=error,
    )


@router.get("/projects/{project_id}/synthesis-status", response_model=SynthesisStatus)
def synthesis_status(project_id: str, db: Session = Depends(get_db), r=Depends(q.get_redis)):
    """
    Status per blok + ringkasan. Job yang sudah `done` difinalisasi di sini juga (idempoten), sehingga
    klien cukup memanggil endpoint ini; tidak perlu memanggil GET /jobs/{id} satu per satu.
    """
    project = get_project_or_404(db, project_id)
    blocks = ordered_blocks(db, project_id)
    for block in blocks:
        recompute_block(block, project)
    db.commit()

    states = []
    for block in blocks:
        latest = q.latest_job_for(r, block.id, block.audio_hash)
        job_status = latest.get("status") if latest else None

        if not svc.is_block_ready(db, block) and job_status == q.STATUS_DONE:
            svc.finalize_job(db, latest["job_id"], latest)  # menyetel active_audio_id bila hash masih sama

        if svc.is_block_ready(db, block):
            asset = db.get(MediaAsset, block.active_audio_id)
            states.append(
                BlockSynthesisState(
                    block_id=block.id, state="ready", asset_id=asset.id, duration_ms=asset.duration_ms
                )
            )
        elif job_status in q.ACTIVE_STATUSES:
            states.append(BlockSynthesisState(block_id=block.id, state="queued", job_id=latest["job_id"]))
        elif job_status in (q.STATUS_FAILED, q.STATUS_DONE):
            # done tetapi file hilang diperlakukan sebagai gagal (sama seperti GET /jobs/{id}).
            error = (latest.get("error") or None) if job_status == q.STATUS_FAILED else "File audio hasil tidak ditemukan."
            states.append(
                BlockSynthesisState(block_id=block.id, state="failed", job_id=latest["job_id"], error=error)
            )
        else:
            states.append(BlockSynthesisState(block_id=block.id, state="missing"))

    count = lambda s: sum(1 for x in states if x.state == s)  # noqa: E731
    return SynthesisStatus(
        total=len(blocks),
        ready=count("ready"),
        queued=count("queued"),
        failed=count("failed"),
        missing=count("missing"),
        blocks=states,
    )
