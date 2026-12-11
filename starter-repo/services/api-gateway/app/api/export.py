from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_project_or_404
from app.core.config import resolve_storage_path
from app.core.export_service import EmptyProjectError, MissingAudioError, export_master
from app.models.database import MediaAsset
from app.schemas import ExportRequest, ExportResponse

router = APIRouter(prefix="/api/v1", tags=["export"])

_MEDIA_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".srt": "application/x-subrip"}


# Sengaja `def` (bukan `async def`): FastAPI menjalankannya di threadpool, sehingga mastering yang
# berat tidak memblokir event loop.
@router.post("/projects/{project_id}/export-master", response_model=ExportResponse)
def export_master_endpoint(project_id: str, payload: ExportRequest, db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    try:
        return export_master(db, project, payload.formats, payload.crossfade_ms)
    except EmptyProjectError:
        raise HTTPException(status_code=422, detail="Proyek belum memiliki blok naskah.")
    except MissingAudioError as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "Beberapa blok belum memiliki audio terbaru. Jalankan synthesize-all terlebih dahulu.",
                "missing_block_ids": exc.block_ids,
            },
        )
    except ValueError as exc:  # mis. audio hening
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/assets/{asset_id}/download")
def download_asset(asset_id: str, db: Session = Depends(get_db)):
    asset = db.get(MediaAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Aset tidak ditemukan.")
    try:
        path = resolve_storage_path(asset.file_path)  # path dari DB, bukan dari input klien
    except ValueError:
        raise HTTPException(status_code=404, detail="Aset tidak ditemukan.")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File aset tidak ditemukan.")
    return FileResponse(
        path,
        media_type=_MEDIA_TYPES.get(Path(path).suffix.lower(), "application/octet-stream"),
        filename=path.name,
    )
