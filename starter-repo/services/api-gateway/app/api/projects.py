from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import ensure_voice_exists, get_db, get_project_or_404
from app.core.block_service import ordered_blocks, recompute_block
from app.core.shared import script_parser
from app.models.database import Project, SceneBlock
from app.schemas import (
    ParseScriptRequest,
    ParseScriptResponse,
    ProjectCreate,
    ProjectDetail,
    ProjectOut,
    ProjectSummary,
    ProjectUpdate,
)

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


@router.get("", response_model=List[ProjectSummary])
def list_projects(db: Session = Depends(get_db)):
    """Daftar proyek, yang terakhir diubah di atas (untuk membuka kembali proyek di UI)."""
    counts = dict(
        db.query(SceneBlock.project_id, func.count(SceneBlock.id)).group_by(SceneBlock.project_id).all()
    )
    projects = db.query(Project).order_by(Project.updated_at.desc(), Project.created_at.desc()).all()
    return [
        ProjectSummary(
            id=p.id,
            title=p.title,
            aspect_ratio=p.aspect_ratio,
            default_voice_id=p.default_voice_id,
            created_at=p.created_at,
            updated_at=p.updated_at,
            block_count=counts.get(p.id, 0),
        )
        for p in projects
    ]


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    if payload.default_voice_id:
        ensure_voice_exists(db, payload.default_voice_id)
    project = Project(
        title=payload.title,
        aspect_ratio=payload.aspect_ratio,
        default_voice_id=payload.default_voice_id,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectDetail)
def get_project(project_id: str, db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    detail = ProjectDetail.model_validate(project)
    detail.blocks = [b for b in ordered_blocks(db, project_id)]
    return detail


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(project_id: str, payload: ProjectUpdate, db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    fields = payload.model_fields_set
    hash_inputs_changed = False

    if "title" in fields and payload.title is not None:
        project.title = payload.title.strip()
    if "default_voice_id" in fields:
        if payload.default_voice_id:
            ensure_voice_exists(db, payload.default_voice_id)
        if project.default_voice_id != payload.default_voice_id:
            project.default_voice_id = payload.default_voice_id
            hash_inputs_changed = True
    if "global_seed" in fields and payload.global_seed is not None:
        if project.global_seed != payload.global_seed:
            project.global_seed = payload.global_seed
            hash_inputs_changed = True

    if hash_inputs_changed:
        for block in ordered_blocks(db, project_id):
            recompute_block(block, project)
    db.commit()
    db.refresh(project)
    return project


@router.post("/{project_id}/parse-script", response_model=ParseScriptResponse)
def parse_script(project_id: str, payload: ParseScriptRequest, db: Session = Depends(get_db)):
    """Pecah naskah dan GANTI seluruh blok proyek (satu transaksi)."""
    project = get_project_or_404(db, project_id)
    try:
        parsed = script_parser.parse(
            text=payload.raw_script,
            sentence_pause_ms=payload.sentence_pause_ms,
            paragraph_pause_ms=payload.paragraph_pause_ms,
        )
        for old in ordered_blocks(db, project_id):
            db.delete(old)
        db.flush()

        new_blocks = []
        for item in parsed:
            block = SceneBlock(
                project_id=project_id,
                order_index=item["order_index"],
                raw_text=item["raw_text"],
                normalized_text=item["normalized_text"],
                pause_after_ms=item["pause_after_ms"],
                speech_speed=1.0,
            )
            recompute_block(block, project)
            db.add(block)
            new_blocks.append(block)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Gagal memproses naskah: {exc}") from exc

    return ParseScriptResponse(total_blocks=len(new_blocks), blocks=new_blocks)
