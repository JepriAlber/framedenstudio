from typing import Iterator

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.database import Project, SceneBlock, SessionLocal, VoiceProfile


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Proyek tidak ditemukan.")
    return project


def get_block_or_404(db: Session, block_id: str) -> SceneBlock:
    block = db.get(SceneBlock, block_id)
    if block is None:
        raise HTTPException(status_code=404, detail="Blok tidak ditemukan.")
    return block


def ensure_voice_exists(db: Session, voice_id: str) -> None:
    if db.get(VoiceProfile, voice_id) is None:
        raise HTTPException(status_code=422, detail="Profil suara tidak ditemukan.")
