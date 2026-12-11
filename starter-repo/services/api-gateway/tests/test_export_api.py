import io
import re

import numpy as np
import pytest
import soundfile as sf

from app.core.config import STORAGE_DIR
from app.models.database import MediaAsset

API = "/api/v1"
SCRIPT = "Kalimat satu di sini. Kalimat dua juga. Kalimat tiga lebih panjang lagi. Kalimat empat penutup."


def make_project(client, script=SCRIPT):
    p = client.post(f"{API}/projects", json={"title": "Export"}).json()
    blocks = client.post(f"{API}/projects/{p['id']}/parse-script", json={"raw_script": script}).json()["blocks"]
    return p, blocks


def render(db, project, block, seconds=1.2, amp=0.4, silent=False):
    """Meniru hasil sintesis: tulis WAV + MediaAsset audio yang hash-nya cocok, lalu aktifkan di blok."""
    from app.models.database import SceneBlock

    rel = f"assets/audio/{block['id']}_{block['audio_hash'][:12]}.wav"
    path = STORAGE_DIR / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    t = np.arange(int(24000 * seconds)) / 24000
    data = np.zeros_like(t) if silent else amp * np.sin(2 * np.pi * (220 + 40 * block["order_index"]) * t)
    sf.write(str(path), data, 24000, subtype="PCM_16")
    asset = MediaAsset(
        project_id=project["id"], block_id=block["id"], asset_type="audio", file_path=rel,
        duration_ms=int(seconds * 1000), metadata_json={"audio_hash": block["audio_hash"], "job_id": f"j-{block['id']}"},
    )
    db.add(asset)
    db.flush()
    db.get(SceneBlock, block["id"]).active_audio_id = asset.id
    db.commit()


def ready_project(client, db, script=SCRIPT, **kw):
    p, blocks = make_project(client, script)
    for b in blocks:
        render(db, p, b, **kw)
    return p, blocks


def parse_srt(text):
    rows = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, re.match(r"(\d+):(\d+):(\d+),(\d+) --> (\d+):(\d+):(\d+),(\d+)", lines[1]).groups())
        rows.append((((h1 * 60 + m1) * 60 + s1) * 1000 + ms1, ((h2 * 60 + m2) * 60 + s2) * 1000 + ms2, lines[2]))
    return rows


def export(client, pid, **body):
    return client.post(f"{API}/projects/{pid}/export-master", json=body)


# ---------- sukses ----------
def test_export_all_formats(client, db):
    p, blocks = ready_project(client, db)
    res = export(client, p["id"])
    assert res.status_code == 200, res.text
    body = res.json()
    assert -14.5 <= body["lufs"] <= -13.5
    assert body["true_peak_db"] <= -1.0
    assert {a["format"] for a in body["assets"]} == {"wav", "mp3", "srt"}
    # total = jumlah durasi audio + jeda yang tercatat di tiap blok
    assert body["duration_ms"] == pytest.approx(4 * 1200 + sum(b["pause_after_ms"] for b in blocks), abs=3)

    by_fmt = {a["format"]: a for a in body["assets"]}
    wav = client.get(f"{API}/assets/{by_fmt['wav']['id']}/download")
    assert wav.status_code == 200 and wav.headers["content-type"] == "audio/wav"
    info = sf.info(io.BytesIO(wav.content))
    assert info.subtype == "PCM_24" and info.samplerate == 44100 and info.channels == 1
    assert info.duration * 1000 == pytest.approx(body["duration_ms"], abs=3)

    mp3 = client.get(f"{API}/assets/{by_fmt['mp3']['id']}/download")
    assert mp3.headers["content-type"] == "audio/mpeg"
    assert sf.info(io.BytesIO(mp3.content)).format == "MP3"

    srt = client.get(f"{API}/assets/{by_fmt['srt']['id']}/download")
    assert srt.headers["content-type"].startswith("application/x-subrip")
    assert b"\r" not in srt.content  # newline LF di semua OS (bukan CRLF hasil terjemahan Windows)
    rows = parse_srt(srt.content.decode("utf-8"))
    assert [r[2] for r in rows] == [b["raw_text"] for b in blocks]  # raw_text, bukan teks ternormalisasi


def test_srt_matches_block_positions_via_api(client, db):
    p, blocks = ready_project(client, db)
    body = export(client, p["id"]).json()
    srt_id = next(a["id"] for a in body["assets"] if a["format"] == "srt")
    rows = parse_srt(client.get(f"{API}/assets/{srt_id}/download").text)
    pauses = [b["pause_after_ms"] for b in blocks]
    cursor = 0
    for (start, end, _), pause in zip(rows, pauses):
        assert abs(start - cursor) < 50 and abs(end - (cursor + 1200)) < 50  # QA-06 (< 50 ms)
        cursor += 1200 + pause


def test_qa06_srt_matches_speech_in_master_wav(client, db):
    """QA-06: batas tiap baris SRT cocok dengan awal/akhir ucapan yang TERUKUR di WAV master (< 50 ms)."""
    p, blocks = ready_project(client, db)
    body = export(client, p["id"], formats=["wav"]).json()
    by_fmt = {a["format"]: a["id"] for a in body["assets"]}
    audio, sr = sf.read(io.BytesIO(client.get(f"{API}/assets/{by_fmt['wav']}/download").content))
    rows = parse_srt(client.get(f"{API}/assets/{by_fmt['srt']}/download").text)

    win = sr // 1000  # ~1 ms
    n = len(audio) // win
    env = np.abs(audio[: n * win]).reshape(n, win).max(axis=1)
    idx = np.flatnonzero(env > env.max() * 10 ** (-45 / 20))
    cuts = np.flatnonzero(np.diff(idx) >= 150)  # celah diam >= 150 ms = batas blok
    starts = [idx[0]] + [idx[c + 1] for c in cuts]
    ends = [idx[c] + 1 for c in cuts] + [idx[-1] + 1]
    to_ms = lambda i: i * win / sr * 1000

    assert len(starts) == len(rows) == len(blocks)
    for (srt_start, srt_end, _), a, b in zip(rows, starts, ends):
        assert abs(to_ms(a) - srt_start) < 50 and abs(to_ms(b) - srt_end) < 50


def test_assets_recorded_as_master_export(client, db):
    p, _ = ready_project(client, db)
    export(client, p["id"])
    rows = db.query(MediaAsset).filter(MediaAsset.asset_type == "master_export").all()
    assert len(rows) == 3
    for row in rows:
        assert row.project_id == p["id"] and row.block_id is None
        assert row.file_path.startswith(f"exports/{p['id']}/master_")
        assert (STORAGE_DIR / row.file_path).is_file()
        assert -14.5 <= row.metadata_json["lufs"] <= -13.5
        assert row.metadata_json["true_peak_db"] <= -1.0
        assert row.metadata_json["total_duration_ms"] == row.duration_ms


def test_only_wav_requested(client, db):
    p, _ = ready_project(client, db)
    body = export(client, p["id"], formats=["wav"]).json()
    assert {a["format"] for a in body["assets"]} == {"wav", "srt"}
    assert not list((STORAGE_DIR / "exports" / p["id"]).glob("*.mp3"))


def test_only_mp3_requested_does_not_keep_wav(client, db):
    p, _ = ready_project(client, db)
    body = export(client, p["id"], formats=["mp3"]).json()
    assert {a["format"] for a in body["assets"]} == {"mp3", "srt"}
    assert not list((STORAGE_DIR / "exports" / p["id"]).glob("*.wav"))


def test_each_export_gets_its_own_files(client, db):
    p, _ = ready_project(client, db)
    a = export(client, p["id"], formats=["wav"]).json()
    b = export(client, p["id"], formats=["wav"]).json()
    assert {x["filename"] for x in a["assets"]}.isdisjoint({x["filename"] for x in b["assets"]})
    assert len(list((STORAGE_DIR / "exports" / p["id"]).glob("*.wav"))) == 2


def test_response_has_no_absolute_paths(client, db):
    p, _ = ready_project(client, db)
    text = export(client, p["id"]).text
    assert str(STORAGE_DIR).replace("\\", "/") not in text.replace("\\\\", "/").replace("\\", "/")


# ---------- 409 / validasi ----------
def test_blocks_without_audio_return_409_with_ids(client, db):
    p, blocks = make_project(client)
    for b in blocks[:2]:
        render(db, p, b)
    res = export(client, p["id"])
    assert res.status_code == 409
    body = res.json()
    assert set(body["missing_block_ids"]) == {blocks[2]["id"], blocks[3]["id"]}
    assert "synthesize-all" in body["detail"]
    assert not (STORAGE_DIR / "exports" / p["id"]).exists()


def test_stale_audio_after_edit_returns_409(client, db):
    p, blocks = ready_project(client, db)
    client.patch(f"{API}/blocks/{blocks[1]['id']}", json={"raw_text": "Kalimat dua sudah diedit."})
    res = export(client, p["id"])
    assert res.status_code == 409 and res.json()["missing_block_ids"] == [blocks[1]["id"]]


def test_stale_audio_after_speed_change_returns_409(client, db):
    p, blocks = ready_project(client, db)
    client.patch(f"{API}/blocks/{blocks[0]['id']}", json={"speech_speed": 1.2})
    assert export(client, p["id"]).status_code == 409


def test_unknown_project_404_and_empty_project_422(client):
    assert export(client, "tidak-ada").status_code == 404
    p = client.post(f"{API}/projects", json={"title": "Kosong"}).json()
    res = export(client, p["id"])
    assert res.status_code == 422 and "belum memiliki blok" in res.json()["detail"]


@pytest.mark.parametrize("body", [{"formats": ["flac"]}, {"formats": []}, {"crossfade_ms": 99}, {"crossfade_ms": -1}])
def test_invalid_request_422(client, db, body):
    p, _ = ready_project(client, db)
    assert export(client, p["id"], **body).status_code == 422


def test_silent_audio_returns_422_and_leaves_no_files(client, db):
    p, _ = ready_project(client, db, silent=True)
    res = export(client, p["id"])
    assert res.status_code == 422 and "hening" in res.json()["detail"]
    assert db.query(MediaAsset).filter(MediaAsset.asset_type == "master_export").count() == 0
    folder = STORAGE_DIR / "exports" / p["id"]
    assert not folder.exists() or list(folder.iterdir()) == []


# ---------- download ----------
def test_download_unknown_asset_404(client):
    assert client.get(f"{API}/assets/tidak-ada/download").status_code == 404


def test_download_path_comes_from_db_and_blocks_traversal(client, db):
    p, _ = make_project(client)
    outside = STORAGE_DIR.parent / "rahasia.txt"
    outside.write_text("rahasia")
    evil = MediaAsset(project_id=p["id"], asset_type="master_export", file_path="../rahasia.txt", metadata_json={})
    db.add(evil)
    db.commit()
    res = client.get(f"{API}/assets/{evil.id}/download")
    assert res.status_code == 404
    assert "rahasia" not in res.text


def test_download_missing_file_404(client, db):
    p, _ = ready_project(client, db)
    body = export(client, p["id"], formats=["wav"]).json()
    wav = next(a for a in body["assets"] if a["format"] == "wav")
    for f in (STORAGE_DIR / "exports" / p["id"]).glob("*.wav"):
        f.unlink()
    assert client.get(f"{API}/assets/{wav['id']}/download").status_code == 404
