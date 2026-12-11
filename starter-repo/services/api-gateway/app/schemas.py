from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Project ----------
class ProjectCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    aspect_ratio: Literal["16:9", "9:16", "1:1"] = "9:16"
    default_voice_id: Optional[str] = None

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Judul tidak boleh kosong.")
        return v


class ProjectUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    default_voice_id: Optional[str] = None
    global_seed: Optional[int] = None


class ProjectOut(ORMModel):
    id: str
    title: str
    aspect_ratio: str
    default_voice_id: Optional[str] = None
    global_seed: int
    created_at: datetime
    updated_at: datetime


# ---------- Block ----------
class BlockOut(ORMModel):
    id: str
    project_id: str
    order_index: int
    raw_text: str
    normalized_text: str
    voice_profile_id: Optional[str] = None
    speech_speed: float
    pause_after_ms: int
    audio_hash: Optional[str] = None
    active_audio_id: Optional[str] = None


class ProjectDetail(ProjectOut):
    blocks: List[BlockOut] = []


class ProjectSummary(ORMModel):
    id: str
    title: str
    aspect_ratio: str
    default_voice_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    block_count: int = 0


class ParseScriptRequest(BaseModel):
    raw_script: str = Field(..., min_length=1, description="Naskah mentah panjang.")
    sentence_pause_ms: int = Field(350, ge=0, le=5000)
    paragraph_pause_ms: int = Field(650, ge=0, le=10000)


class ParseScriptResponse(BaseModel):
    total_blocks: int
    blocks: List[BlockOut]


class BlockUpdate(BaseModel):
    raw_text: Optional[str] = None
    speech_speed: Optional[float] = Field(None, ge=0.75, le=1.5)
    pause_after_ms: Optional[int] = Field(None, ge=0, le=10000)
    voice_profile_id: Optional[str] = None  # boleh null eksplisit = ikut suara proyek

    @field_validator("raw_text")
    @classmethod
    def _text_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("Teks blok tidak boleh kosong.")
        return v.strip() if v is not None else v


class SplitRequest(BaseModel):
    position: int = Field(..., ge=1, description="Indeks karakter di raw_text tempat blok dipecah.")


class MergeRequest(BaseModel):
    block_ids: List[str] = Field(..., min_length=2, max_length=2)


class SplitResponse(BaseModel):
    blocks: List[BlockOut]


# ---------- Sintesis ----------
class SynthesizeResult(BaseModel):
    status: Literal["cached", "queued", "running"]
    asset_id: Optional[str] = None
    job_id: Optional[str] = None


class JobRef(BaseModel):
    block_id: str
    job_id: str


class SynthesizeAllResult(BaseModel):
    cached: int
    queued: int
    in_progress: int
    jobs: List[JobRef]


class JobOut(BaseModel):
    job_id: str
    status: Literal["queued", "running", "done", "failed"]
    block_id: Optional[str] = None
    asset_id: Optional[str] = None
    duration_ms: Optional[int] = None
    error: Optional[str] = None


class BlockSynthesisState(BaseModel):
    block_id: str
    state: Literal["ready", "queued", "failed", "missing"]
    asset_id: Optional[str] = None  # ada bila state == "ready"
    duration_ms: Optional[int] = None
    job_id: Optional[str] = None
    error: Optional[str] = None


class SynthesisStatus(BaseModel):
    total: int
    ready: int
    queued: int
    failed: int
    missing: int
    blocks: List[BlockSynthesisState] = []  # urut sesuai order_index


# ---------- Export master ----------
class ExportRequest(BaseModel):
    formats: List[Literal["wav", "mp3"]] = Field(default_factory=lambda: ["wav", "mp3"], min_length=1)
    crossfade_ms: int = Field(15, ge=0, le=50)

    @field_validator("formats")
    @classmethod
    def _unique(cls, v):
        return list(dict.fromkeys(v))


class ExportAsset(BaseModel):
    id: str
    format: Literal["wav", "mp3", "srt"]
    filename: str
    size_bytes: int


class ExportResponse(BaseModel):
    duration_ms: int
    lufs: Optional[float] = None
    true_peak_db: Optional[float] = None
    assets: List[ExportAsset]


# ---------- Voice Vault ----------
class VoiceUpdate(BaseModel):
    """Perubahan metadata profil suara. File audio referensi tidak bisa diganti (unggah profil baru)."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    reference_text: Optional[str] = Field(default=None, min_length=1, max_length=2000)
    default_speed: Optional[float] = Field(default=None, ge=0.75, le=1.5)

    @field_validator("name", "reference_text")
    @classmethod
    def _strip_not_blank(cls, v):
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("Tidak boleh kosong.")
        return v


class VoiceOut(BaseModel):
    """Sengaja tanpa path file internal (reference_audio_path / embedding_path)."""

    id: str
    name: str
    engine_type: str
    reference_text: str
    default_speed: float
    duration_s: Optional[float] = None
    created_at: datetime
