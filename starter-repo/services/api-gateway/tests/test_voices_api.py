import io
import uuid
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from app.api import voices as voices_module
from app.core.audio_validation import SampleValidationError, validate_reference_sample
from app.core.config import STORAGE_DIR
from app.models.database import Project, SceneBlock

API = "/api/v1"
VOICE_DIR = STORAGE_DIR / "voice_samples"


def make_wav_bytes(seconds=5.0, sr=24000, channels=1, subtype="PCM_16") -> bytes:
    t = np.linspace(0, seconds, int(sr * seconds), endpoint=False)
    data = 0.3 * np.sin(2 * np.pi * 440 * t)
    if channels > 1:
        data = np.stack([data] * channels, axis=1)
    buf = io.BytesIO()
    sf.write(buf, data, sr, format="WAV", subtype=subtype)
    return buf.getvalue()


def upload(client, content: bytes, filename="sample.wav", **form):
    data = {"name": "Narasi Santai", "reference_text": "Halo ini transkrip."}
    data.update(form)
    return client.post(f"{API}/voices", data=data, files={"file": (filename, content, "audio/wav")})


def stray_files():
    return [p.name for p in VOICE_DIR.iterdir()] if VOICE_DIR.exists() else []


@pytest.fixture(autouse=True)
def _clean_voice_dir():
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    for p in VOICE_DIR.iterdir():
        p.unlink()
    yield


# ---------- unit: validate_reference_sample ----------
def _write(tmp_path: Path, content: bytes, name="a.wav") -> Path:
    p = tmp_path / name
    p.write_bytes(content)
    return p


def test_validate_ok(tmp_path):
    meta = validate_reference_sample(_write(tmp_path, make_wav_bytes(5)))
    assert meta["duration_s"] == pytest.approx(5.0, abs=0.01)
    assert meta["sample_rate"] == 24000 and meta["channels"] == 1


@pytest.mark.parametrize(
    "content,msg",
    [
        (make_wav_bytes(1), "terlalu pendek"),
        (make_wav_bytes(31), "terlalu panjang"),
        (make_wav_bytes(5, sr=16000), "Sample rate terlalu rendah"),
        (make_wav_bytes(5, channels=3), "Maksimal 2 channel"),
        (b"ini bukan audio sama sekali", "bukan audio WAV"),
    ],
)
def test_validate_rejects(tmp_path, content, msg):
    with pytest.raises(SampleValidationError, match=msg):
        validate_reference_sample(_write(tmp_path, content))


def test_validate_rejects_non_wav_format(tmp_path):
    buf = io.BytesIO()
    sf.write(buf, np.zeros(24000 * 5), 24000, format="FLAC")
    with pytest.raises(SampleValidationError, match="bukan audio WAV"):
        validate_reference_sample(_write(tmp_path, buf.getvalue(), "a.wav"))


def test_validate_rejects_8bit(tmp_path):
    with pytest.raises(SampleValidationError, match="bit-depth"):
        validate_reference_sample(_write(tmp_path, make_wav_bytes(5, subtype="PCM_U8")))


# ---------- API ----------
def test_upload_valid_wav(client):
    r = upload(client, make_wav_bytes(5), engine_type="gpt_sovits", default_speed="1.1")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "Narasi Santai" and body["default_speed"] == 1.1
    assert body["duration_s"] == pytest.approx(5.0, abs=0.01)
    assert "reference_audio_path" not in body and "embedding_path" not in body
    assert f"{body['id']}.wav" in stray_files()


def test_upload_ignores_client_filename(client):
    r = upload(client, make_wav_bytes(5), filename="../../evil.wav")
    assert r.status_code == 201
    assert sorted(stray_files()) == [f"{r.json()['id']}.wav"]


def test_qa01_too_short_rejected_no_leftovers(client):
    r = upload(client, make_wav_bytes(1))
    assert r.status_code == 422 and "terlalu pendek" in r.json()["detail"]
    assert stray_files() == []
    assert client.get(f"{API}/voices").json() == []


def test_qa01_text_file_named_wav_rejected(client):
    r = upload(client, b"hanya teks biasa", filename="suara.wav")
    assert r.status_code == 422 and "bukan audio WAV" in r.json()["detail"]
    assert stray_files() == []


def test_gpt_sovits_rejects_reference_longer_than_10s(client):
    # GPT-SoVITS menolak referensi di luar 3-10 detik (OSError di TTS.py) -> tolak sejak unggahan.
    r = upload(client, make_wav_bytes(12), engine_type="gpt_sovits")
    assert r.status_code == 422
    assert "maksimal 10 detik" in r.json()["detail"] and "gpt_sovits" in r.json()["detail"]
    assert stray_files() == []


def test_gpt_sovits_accepts_exactly_10s_and_openvoice_keeps_30s_limit(client):
    assert upload(client, make_wav_bytes(10), engine_type="gpt_sovits").status_code == 201
    assert upload(client, make_wav_bytes(12), engine_type="openvoice").status_code == 201
    assert upload(client, make_wav_bytes(31), engine_type="openvoice").status_code == 422


def test_upload_low_sample_rate_rejected(client):
    r = upload(client, make_wav_bytes(5, sr=16000))
    assert r.status_code == 422 and "Sample rate" in r.json()["detail"]
    assert stray_files() == []


@pytest.mark.parametrize(
    "form",
    [
        {"reference_text": "   "},
        {"name": "  "},
        {"engine_type": "elevenlabs"},
        {"default_speed": "2.5"},
        {"default_speed": "0.5"},
    ],
)
def test_upload_field_validation_422(client, form):
    r = upload(client, make_wav_bytes(5), **form)
    assert r.status_code == 422
    assert stray_files() == []


def test_upload_missing_file_422(client):
    r = client.post(f"{API}/voices", data={"name": "x", "reference_text": "y"})
    assert r.status_code == 422


def test_upload_too_large_413_no_leftovers(client, monkeypatch):
    monkeypatch.setattr(voices_module, "MAX_UPLOAD_BYTES", 1000)
    r = upload(client, make_wav_bytes(5))
    assert r.status_code == 413
    assert stray_files() == []


def test_list_voices_newest_first(client):
    a = upload(client, make_wav_bytes(5), name="Pertama").json()
    b = upload(client, make_wav_bytes(5), name="Kedua").json()
    names = [v["name"] for v in client.get(f"{API}/voices").json()]
    assert names == ["Kedua", "Pertama"]
    assert {a["id"], b["id"]} == {v["id"] for v in client.get(f"{API}/voices").json()}


def test_delete_voice(client):
    v = upload(client, make_wav_bytes(5)).json()
    assert client.delete(f"{API}/voices/{v['id']}").status_code == 204
    assert client.get(f"{API}/voices").json() == []
    assert stray_files() == []
    assert client.delete(f"{API}/voices/{v['id']}").status_code == 404


def test_delete_voice_in_use_by_project_409(client, db):
    v = upload(client, make_wav_bytes(5)).json()
    db.add(Project(id=str(uuid.uuid4()), title="P", default_voice_id=v["id"]))
    db.commit()
    r = client.delete(f"{API}/voices/{v['id']}")
    assert r.status_code == 409
    assert f"{v['id']}.wav" in stray_files()


def test_delete_voice_in_use_by_block_409(client, db):
    v = upload(client, make_wav_bytes(5)).json()
    pid = str(uuid.uuid4())
    db.add(Project(id=pid, title="P"))
    db.add(SceneBlock(project_id=pid, order_index=0, raw_text="a", normalized_text="a", voice_profile_id=v["id"]))
    db.commit()
    assert client.delete(f"{API}/voices/{v['id']}").status_code == 409


def test_voice_usable_as_project_default(client):
    v = upload(client, make_wav_bytes(5)).json()
    r = client.post(f"{API}/projects", json={"title": "Pakai suara", "default_voice_id": v["id"]})
    assert r.status_code == 201 and r.json()["default_voice_id"] == v["id"]


def test_voice_sample_playback(client):
    v = upload(client, make_wav_bytes(5)).json()
    res = client.get(f"{API}/voices/{v['id']}/sample")
    assert res.status_code == 200 and res.headers["content-type"] == "audio/wav"
    assert sf.info(io.BytesIO(res.content)).duration == pytest.approx(5.0, abs=0.01)


def test_voice_sample_missing_voice_or_file_404(client):
    assert client.get(f"{API}/voices/tidak-ada/sample").status_code == 404
    v = upload(client, make_wav_bytes(5)).json()
    for f in VOICE_DIR.glob("*.wav"):
        f.unlink()
    assert client.get(f"{API}/voices/{v['id']}/sample").status_code == 404


def test_update_voice_metadata(client):
    voice = upload(client, make_wav_bytes()).json()
    r = client.patch(f"{API}/voices/{voice['id']}", json={"reference_text": "  Teks baru.  ", "default_speed": 1.1})
    assert r.status_code == 200
    body = r.json()
    assert body["reference_text"] == "Teks baru."
    assert body["default_speed"] == 1.1
    assert body["name"] == voice["name"]


def test_update_voice_rejects_blank_and_unknown(client):
    voice = upload(client, make_wav_bytes()).json()
    assert client.patch(f"{API}/voices/{voice['id']}", json={"reference_text": "   "}).status_code == 422
    assert client.patch(f"{API}/voices/{voice['id']}", json={"default_speed": 3}).status_code == 422
    assert client.patch(f"{API}/voices/{uuid.uuid4()}", json={"name": "x"}).status_code == 404


def test_voxcpm_voice_is_stored_and_listed(client):
    r = upload(client, make_wav_bytes(12), engine_type="voxcpm")  # 12 s: ditolak GPT-SoVITS, boleh VoxCPM
    assert r.status_code == 201, r.text
    assert r.json()["engine_type"] == "voxcpm"
    assert any(v["engine_type"] == "voxcpm" for v in client.get(f"{API}/voices").json())


def test_voxcpm_still_rejects_too_short_and_too_long(client):
    assert upload(client, make_wav_bytes(2), engine_type="voxcpm").status_code == 422
    assert upload(client, make_wav_bytes(31), engine_type="voxcpm").status_code == 422
