from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

import json

from app.core.config import STORAGE_DIR
from app.core.queue import get_redis
from app.api import blocks as blocks_api
from app.api import export as export_api
from app.api import projects as projects_api
from app.api import synthesis as synthesis_api
from app.api import voices as voices_api
from app.core.shared import script_parser
from app.models.database import init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    for sub in ("voice_samples", "assets/audio", "assets/images", "assets/videos", "exports"):
        (STORAGE_DIR / sub).mkdir(parents=True, exist_ok=True)
    init_db()
    yield


app = FastAPI(
    title="FrameDen Studio API Gateway",
    description="Orkestrator Multimodal untuk Audio Voice Cloning (MVP), Image Generation, dan Video Assembly.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(projects_api.router)
app.include_router(blocks_api.router)
app.include_router(voices_api.router)
app.include_router(synthesis_api.router)
app.include_router(export_api.router)

# UI Studio: HTML/CSS/JS biasa tanpa langkah build, disajikan di /studio (lihat app/static/studio).
STUDIO_DIR = Path(__file__).parent / "static" / "studio"
class NoCacheStaticFiles(StaticFiles):
    """Browser wajib memvalidasi ulang (ETag) tiap kali; tanpa ini UI lama bisa tersimpan berjam-jam."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/studio", NoCacheStaticFiles(directory=STUDIO_DIR, html=True), name="studio")


@app.get("/", include_in_schema=False)
def root_redirect():
    return RedirectResponse(url="/studio/")


@app.exception_handler(RedisError)
async def redis_unavailable_handler(_: Request, __: RedisError):
    return JSONResponse(status_code=503, content={"detail": "Antrean tidak tersedia."})


class ParseScriptRequest(BaseModel):
    raw_script: str = Field(..., min_length=1, description="Naskah mentah panjang yang akan dipecah menjadi blok.")
    sentence_pause_ms: int = Field(350, ge=0, le=5000)
    paragraph_pause_ms: int = Field(650, ge=0, le=10000)


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "project": "FrameDen Studio",
        "service": "framedenstudio-api-gateway",
        "modules": {
            "audio_studio": "active (MVP)",
            "image_studio": "planned (Phase 2)",
            "video_studio": "planned (Phase 3)",
        },
    }


@app.get("/api/v1/system/worker")
def worker_status(r=Depends(get_redis)):
    """Apakah worker TTS aktif dan memakai mode apa ('mock' = nada uji, 'real' = suara sungguhan)."""
    try:
        raw = r.get("worker:tts:info")
    except RedisError:
        return {"online": False, "backend": None, "redis": False}
    if not raw:
        return {"online": False, "backend": None, "redis": True}
    try:
        info = json.loads(raw)
    except ValueError:
        return {"online": False, "backend": None, "redis": True}
    return {"online": True, "backend": info.get("backend"), "redis": True}


@app.post("/api/v1/utils/parse-script")
def preview_parse_script(payload: ParseScriptRequest):
    """
    Memecah naskah panjang menjadi blok-blok kalimat dan menormalisasi angka,
    mata uang, serta istilah di kamus pelafalan Bahasa Indonesia.
    """
    try:
        blocks = script_parser.parse(
            text=payload.raw_script,
            sentence_pause_ms=payload.sentence_pause_ms,
            paragraph_pause_ms=payload.paragraph_pause_ms,
        )
        return {
            "total_blocks": len(blocks),
            "blocks": blocks,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
