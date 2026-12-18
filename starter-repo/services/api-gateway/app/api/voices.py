import uuid
from pathlib import Path
from typing import List, Optional

import soundfile as sf
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.audio_validation import SampleValidationError, validate_reference_sample
from app.core.config import STORAGE_DIR, resolve_storage_path
from app.models.database import Project, SceneBlock, VoiceProfile
from app.schemas import VoiceOut, VoiceUpdate

router = APIRouter(prefix="/api/v1/voices", tags=["voice-vault"])

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ALLOWED_ENGINES = {"gpt_sovits", "openvoice", "voxcpm"}
# GPT-SoVITS menolak referensi di luar 3-10 detik (TTS.py: OSError). Batas umum 3-30 s ada di audio_validation.
ENGINE_MAX_REFERENCE_S = {"gpt_sovits": 10.0}
_CHUNK = 1024 * 1024


def _duration_of(voice: VoiceProfile) -> Optional[float]:
    try:
        return round(float(sf.info(str(resolve_storage_path(voice.reference_audio_path))).duration), 3)
    except Exception:
        return None  # file hilang/korup: jangan merusak daftar


def _to_out(voice: VoiceProfile, duration_s: Optional[float] = None) -> VoiceOut:
    return VoiceOut(
        id=voice.id,
        name=voice.name,
        engine_type=voice.engine_type,
        reference_text=voice.reference_text,
        default_speed=voice.default_speed,
        duration_s=duration_s if duration_s is not None else _duration_of(voice),
        created_at=voice.created_at,
    )


async def _save_upload_to_temp(file: UploadFile, tmp_path: Path) -> None:
    written = 0
    with open(tmp_path, "wb") as out:
        while True:
            chunk = await file.read(_CHUNK)
            if not chunk:
                break
            written += len(chunk)
            if written > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="Ukuran file melebihi batas 50 MB.")
            out.write(chunk)


@router.post("", response_model=VoiceOut, status_code=201)
async def create_voice(
    name: str = Form(...),
    reference_text: str = Form(...),
    file: UploadFile = File(...),
    engine_type: str = Form("gpt_sovits"),
    default_speed: float = Form(1.0),
    db: Session = Depends(get_db),
):
    name = name.strip()
    reference_text = reference_text.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Nama profil tidak boleh kosong.")
    if not reference_text:
        raise HTTPException(status_code=422, detail="Transkrip referensi tidak boleh kosong.")
    if engine_type not in ALLOWED_ENGINES:
        raise HTTPException(status_code=422, detail="engine_type harus 'gpt_sovits', 'voxcpm', atau 'openvoice'.")
    if not 0.75 <= default_speed <= 1.5:
        raise HTTPException(status_code=422, detail="default_speed harus antara 0.75 dan 1.5.")

    voice_id = str(uuid.uuid4())
    voices_dir = STORAGE_DIR / "voice_samples"
    voices_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = voices_dir / f".upload_{voice_id}.tmp"
    final_rel = f"voice_samples/{voice_id}.wav"
    final_path = resolve_storage_path(final_rel)

    try:
        await _save_upload_to_temp(file, tmp_path)
        try:
            meta = validate_reference_sample(tmp_path)
        except SampleValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        limit = ENGINE_MAX_REFERENCE_S.get(engine_type)
        if limit is not None and meta["duration_s"] > limit:
            raise HTTPException(
                status_code=422,
                detail=f"Untuk engine {engine_type} durasi sampel maksimal {limit:g} detik (batas model).",
            )
        tmp_path.replace(final_path)  # pindah ke lokasi final hanya setelah valid

        voice = VoiceProfile(
            id=voice_id,
            name=name,
            engine_type=engine_type,
            reference_audio_path=final_rel,
            reference_text=reference_text,
            default_speed=default_speed,
        )
        try:
            db.add(voice)
            db.commit()
        except Exception:
            db.rollback()
            final_path.unlink(missing_ok=True)
            raise
        db.refresh(voice)
        return _to_out(voice, duration_s=meta["duration_s"])
    finally:
        tmp_path.unlink(missing_ok=True)
        await file.close()


@router.get("", response_model=List[VoiceOut])
def list_voices(db: Session = Depends(get_db)):
    voices = db.query(VoiceProfile).order_by(VoiceProfile.created_at.desc()).all()
    return [_to_out(v) for v in voices]


@router.patch("/{voice_id}", response_model=VoiceOut)
def update_voice(voice_id: str, body: VoiceUpdate, db: Session = Depends(get_db)):
    """
    Ubah nama, transkrip, atau kecepatan bawaan. Hash audio blok TIDAK memuat transkrip, jadi blok
    yang sudah dirender perlu 'Render ulang' bila transkrip diubah.
    """
    voice = db.get(VoiceProfile, voice_id)
    if voice is None:
        raise HTTPException(status_code=404, detail="Profil suara tidak ditemukan.")
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(voice, field, value)
    db.commit()
    db.refresh(voice)
    return _to_out(voice)


@router.get("/{voice_id}/sample")
def get_voice_sample(voice_id: str, db: Session = Depends(get_db)):
    """Putar ulang sampel referensi (untuk memeriksa suara di Voice Vault). Path dari DB, bukan input klien."""
    voice = db.get(VoiceProfile, voice_id)
    if voice is None:
        raise HTTPException(status_code=404, detail="Profil suara tidak ditemukan.")
    try:
        path = resolve_storage_path(voice.reference_audio_path)
    except ValueError:
        raise HTTPException(status_code=404, detail="File sampel tidak ditemukan.")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File sampel tidak ditemukan.")
    return FileResponse(path, media_type="audio/wav", filename=f"{voice.name}.wav")


@router.delete("/{voice_id}", status_code=204)
def delete_voice(voice_id: str, db: Session = Depends(get_db)):
    voice = db.get(VoiceProfile, voice_id)
    if voice is None:
        raise HTTPException(status_code=404, detail="Profil suara tidak ditemukan.")

    in_use = (
        db.query(Project.id).filter(Project.default_voice_id == voice_id).first() is not None
        or db.query(SceneBlock.id).filter(SceneBlock.voice_profile_id == voice_id).first() is not None
    )
    if in_use:
        raise HTTPException(status_code=409, detail="Profil suara masih dipakai oleh proyek atau blok.")

    audio_path = resolve_storage_path(voice.reference_audio_path)
    db.delete(voice)
    db.commit()
    audio_path.unlink(missing_ok=True)
    return Response(status_code=204)
