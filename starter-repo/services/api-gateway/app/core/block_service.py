from typing import List

from sqlalchemy.orm import Session

from app.core.script_parser import ScriptParser
from app.core.shared import script_parser
from app.models.database import Project, SceneBlock


def effective_voice_id(block: SceneBlock, project: Project) -> str:
    return block.voice_profile_id or project.default_voice_id or "default"


def recompute_block(block: SceneBlock, project: Project, renormalize: bool = False) -> SceneBlock:
    """
    Satu-satunya tempat yang menghitung ulang `normalized_text` (opsional) dan `audio_hash`.
    `active_audio_id` sengaja tidak disentuh (cache dipakai brief6).
    """
    if renormalize:
        block.normalized_text = script_parser.normalize_text(block.raw_text)
    block.audio_hash = ScriptParser.compute_block_hash(
        block.normalized_text,
        effective_voice_id(block, project),
        block.speech_speed if block.speech_speed is not None else 1.0,
        project.global_seed if project.global_seed is not None else 42,
    )
    return block


def ordered_blocks(db: Session, project_id: str) -> List[SceneBlock]:
    return (
        db.query(SceneBlock)
        .filter(SceneBlock.project_id == project_id)
        .order_by(SceneBlock.order_index)
        .all()
    )


def reindex_blocks(db: Session, project_id: str) -> List[SceneBlock]:
    """Rapatkan order_index menjadi 0..n-1 sesuai urutan saat ini."""
    blocks = ordered_blocks(db, project_id)
    for idx, blk in enumerate(blocks):
        blk.order_index = idx
    return blocks
