import uuid
from datetime import datetime
from sqlalchemy import (
    Column,
    String,
    Integer,
    Float,
    Text,
    DateTime,
    ForeignKey,
    JSON,
    create_engine,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

from app.core.config import DATABASE_URL

_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=_connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def generate_uuid() -> str:
    return str(uuid.uuid4())


class Project(Base):
    __tablename__ = "projects"

    id = Column(String, primary_key=True, default=generate_uuid)
    title = Column(String(255), nullable=False)
    aspect_ratio = Column(String(16), default="9:16")  # 9:16 untuk Shorts/Reels, 16:9 untuk YouTube
    default_voice_id = Column(String, ForeignKey("voice_profiles.id"), nullable=True)
    style_prompt_prefix = Column(Text, nullable=True)  # Untuk konsistensi gaya gambar (Fase 2)
    global_seed = Column(Integer, default=42)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    blocks = relationship("SceneBlock", back_populates="project", cascade="all, delete-orphan")


class VoiceProfile(Base):
    __tablename__ = "voice_profiles"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String(150), nullable=False)
    engine_type = Column(String(50), default="gpt_sovits")  # gpt_sovits | voxcpm | openvoice
    reference_audio_path = Column(String(512), nullable=False)
    reference_text = Column(Text, nullable=False)
    embedding_path = Column(String(512), nullable=True)
    default_speed = Column(Float, default=1.0)
    created_at = Column(DateTime, default=datetime.utcnow)


class SceneBlock(Base):
    """
    Unit inti studio yang menghubungkan satu blok naskah dengan aset Audio, Gambar, dan Video.
    """
    __tablename__ = "scene_blocks"

    id = Column(String, primary_key=True, default=generate_uuid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    order_index = Column(Integer, nullable=False)

    # Teks & Narasi (MVP)
    raw_text = Column(Text, nullable=False)
    normalized_text = Column(Text, nullable=False)
    voice_profile_id = Column(String, ForeignKey("voice_profiles.id"), nullable=True)
    speech_speed = Column(Float, default=1.0)
    pause_after_ms = Column(Integer, default=350)
    audio_hash = Column(String(64), nullable=True, index=True)

    # Prompt Visual (Fase 2 & 3)
    visual_prompt = Column(Text, nullable=True)

    # Relasi ke aset aktif per modalitas.
    # Sengaja tanpa ForeignKey ke media_assets: menghindari circular FK
    # (scene_blocks <-> media_assets) yang merepotkan di SQLite.
    active_audio_id = Column(String, nullable=True)
    active_image_id = Column(String, nullable=True)
    active_video_id = Column(String, nullable=True)

    project = relationship("Project", back_populates="blocks")


class MediaAsset(Base):
    __tablename__ = "media_assets"

    id = Column(String, primary_key=True, default=generate_uuid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    block_id = Column(String, ForeignKey("scene_blocks.id"), nullable=True, index=True)
    asset_type = Column(String(32), nullable=False)  # audio | image | video | master_export
    file_path = Column(String(512), nullable=False)
    duration_ms = Column(Integer, nullable=True)
    metadata_json = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow)


def init_db():
    Base.metadata.create_all(bind=engine)
