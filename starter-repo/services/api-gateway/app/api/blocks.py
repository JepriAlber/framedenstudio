from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.deps import ensure_voice_exists, get_block_or_404, get_db
from app.core.block_service import ordered_blocks, recompute_block, reindex_blocks
from app.models.database import Project, SceneBlock
from app.schemas import BlockOut, BlockUpdate, MergeRequest, SplitRequest, SplitResponse

router = APIRouter(prefix="/api/v1/blocks", tags=["blocks"])

DEFAULT_SENTENCE_PAUSE_MS = 350


# NB: rute statis ("/merge") harus didaftarkan sebelum rute dinamis ("/{block_id}").
@router.post("/merge", response_model=BlockOut)
def merge_blocks(payload: MergeRequest, db: Session = Depends(get_db)):
    first_id, second_id = payload.block_ids
    if first_id == second_id:
        raise HTTPException(status_code=422, detail="Dua blok yang digabung harus berbeda.")
    a = get_block_or_404(db, first_id)
    b = get_block_or_404(db, second_id)
    if a.project_id != b.project_id:
        raise HTTPException(status_code=422, detail="Blok harus berasal dari proyek yang sama.")
    first, second = sorted((a, b), key=lambda blk: blk.order_index)
    if second.order_index - first.order_index != 1:
        raise HTTPException(status_code=422, detail="Blok yang digabung harus bersebelahan.")

    project = db.get(Project, first.project_id)
    first.raw_text = f"{first.raw_text.strip()} {second.raw_text.strip()}"
    first.pause_after_ms = second.pause_after_ms
    recompute_block(first, project, renormalize=True)
    db.delete(second)
    db.flush()
    reindex_blocks(db, first.project_id)
    db.commit()
    db.refresh(first)
    return first


@router.patch("/{block_id}", response_model=BlockOut)
def update_block(block_id: str, payload: BlockUpdate, db: Session = Depends(get_db)):
    block = get_block_or_404(db, block_id)
    project = db.get(Project, block.project_id)
    fields = payload.model_fields_set

    if "voice_profile_id" in fields and payload.voice_profile_id:
        ensure_voice_exists(db, payload.voice_profile_id)

    text_changed = False
    if "raw_text" in fields and payload.raw_text is not None and payload.raw_text != block.raw_text:
        block.raw_text = payload.raw_text
        text_changed = True
    if "speech_speed" in fields and payload.speech_speed is not None:
        block.speech_speed = payload.speech_speed
    if "pause_after_ms" in fields and payload.pause_after_ms is not None:
        block.pause_after_ms = payload.pause_after_ms
    if "voice_profile_id" in fields:
        block.voice_profile_id = payload.voice_profile_id

    recompute_block(block, project, renormalize=text_changed)
    db.commit()
    db.refresh(block)
    return block


@router.delete("/{block_id}", status_code=204)
def delete_block(block_id: str, db: Session = Depends(get_db)):
    block = get_block_or_404(db, block_id)
    project_id = block.project_id
    db.delete(block)
    db.flush()
    reindex_blocks(db, project_id)
    db.commit()
    return Response(status_code=204)


@router.post("/{block_id}/split", response_model=SplitResponse)
def split_block(block_id: str, payload: SplitRequest, db: Session = Depends(get_db)):
    block = get_block_or_404(db, block_id)
    project = db.get(Project, block.project_id)

    left = block.raw_text[: payload.position].strip()
    right = block.raw_text[payload.position :].strip()
    if not left or not right:
        raise HTTPException(status_code=422, detail="Posisi pemisahan menghasilkan blok kosong.")

    # Geser blok setelahnya satu posisi ke belakang.
    for later in ordered_blocks(db, block.project_id):
        if later.order_index > block.order_index:
            later.order_index += 1

    new_block = SceneBlock(
        project_id=block.project_id,
        order_index=block.order_index + 1,
        raw_text=right,
        normalized_text="",
        voice_profile_id=block.voice_profile_id,
        speech_speed=block.speech_speed,
        pause_after_ms=block.pause_after_ms,  # bagian kanan mewarisi jeda asli
    )
    block.raw_text = left
    block.pause_after_ms = DEFAULT_SENTENCE_PAUSE_MS
    recompute_block(block, project, renormalize=True)
    recompute_block(new_block, project, renormalize=True)
    db.add(new_block)
    db.commit()
    db.refresh(block)
    db.refresh(new_block)
    return SplitResponse(blocks=[block, new_block])
