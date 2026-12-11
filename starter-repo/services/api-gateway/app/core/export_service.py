from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

from sqlalchemy.orm import Session

from app.core.audio_dsp import AudioMasteringPipeline
from app.core.block_service import ordered_blocks, recompute_block
from app.core.config import TARGET_LUFS, resolve_storage_path
from app.core.synthesis_service import is_block_ready
from app.models.database import MediaAsset, Project


class EmptyProjectError(Exception):
    """Proyek belum memiliki blok."""


class MissingAudioError(Exception):
    """Ada blok tanpa audio terbaru."""

    def __init__(self, block_ids: List[str]):
        super().__init__("Beberapa blok belum memiliki audio terbaru.")
        self.block_ids = block_ids


def export_master(db: Session, project: Project, formats: List[str], crossfade_ms: int) -> Dict:
    blocks = ordered_blocks(db, project.id)
    if not blocks:
        raise EmptyProjectError()

    for block in blocks:
        recompute_block(block, project)  # hash tidak boleh basi saat membandingkan dengan aset
    missing = [b.id for b in blocks if not is_block_ready(db, b)]
    db.commit()
    if missing:
        raise MissingAudioError(missing)

    items = []
    for block in blocks:
        asset = db.get(MediaAsset, block.active_audio_id)
        items.append(
            {
                "audio_path": resolve_storage_path(asset.file_path),
                "raw_text": block.raw_text,
                "pause_after_ms": block.pause_after_ms or 0,
            }
        )

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    rel_dir = f"exports/{project.id}"
    rel = {ext: f"{rel_dir}/master_{stamp}.{ext}" for ext in ("wav", "mp3", "srt")}
    wav_path = resolve_storage_path(rel["wav"])
    srt_path = resolve_storage_path(rel["srt"])
    mp3_path = resolve_storage_path(rel["mp3"]) if "mp3" in formats else None

    pipeline = AudioMasteringPipeline(target_lufs=TARGET_LUFS)
    pipeline.assemble_and_master(items, wav_path, srt_path, crossfade_ms=crossfade_ms, mp3_path=mp3_path)
    report = pipeline.last_report

    kept = [ext for ext in ("wav", "mp3") if ext in formats] + ["srt"]
    if "wav" not in formats:  # WAV hanya perantara; tidak diminta -> jangan disimpan
        wav_path.unlink(missing_ok=True)

    created_files: List[Path] = [resolve_storage_path(rel[ext]) for ext in kept]
    try:
        assets = []
        for ext in kept:
            asset = MediaAsset(
                project_id=project.id,
                block_id=None,
                asset_type="master_export",
                file_path=rel[ext],
                duration_ms=report["total_duration_ms"],
                metadata_json={
                    "format": ext,
                    "lufs": report["lufs"],
                    "true_peak_db": report["true_peak_db"],
                    "total_duration_ms": report["total_duration_ms"],
                    "crossfade_ms": crossfade_ms,
                    "target_lufs": TARGET_LUFS,
                },
            )
            db.add(asset)
            assets.append(asset)
        db.commit()
    except Exception:
        db.rollback()
        for path in created_files:
            path.unlink(missing_ok=True)
        raise

    return {
        "duration_ms": report["total_duration_ms"],
        "lufs": report["lufs"],
        "true_peak_db": report["true_peak_db"],
        "assets": [
            {
                "id": a.id,
                "format": a.metadata_json["format"],
                "filename": Path(a.file_path).name,
                "size_bytes": resolve_storage_path(a.file_path).stat().st_size,
            }
            for a in assets
        ],
    }
