import uuid

import pytest

from app.models.database import VoiceProfile

API = "/api/v1"


def _make_voice(db, name="Suara Uji"):
    v = VoiceProfile(id=str(uuid.uuid4()), name=name, reference_audio_path="voice_samples/x.wav", reference_text="halo")
    db.add(v)
    db.commit()
    return v.id


def _project(client, **kw):
    r = client.post(f"{API}/projects", json={"title": "Video Uji", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _parsed(client, script="Satu kalimat. Dua kalimat. Tiga kalimat."):
    p = _project(client)
    r = client.post(f"{API}/projects/{p['id']}/parse-script", json={"raw_script": script})
    assert r.status_code == 200, r.text
    return p, r.json()["blocks"]


# ---------- Project ----------
def test_create_and_get_project(client):
    p = _project(client, aspect_ratio="16:9")
    assert p["aspect_ratio"] == "16:9" and p["global_seed"] == 42
    r = client.get(f"{API}/projects/{p['id']}")
    assert r.status_code == 200 and r.json()["blocks"] == []


def test_create_project_validation(client, db):
    assert client.post(f"{API}/projects", json={"title": "  "}).status_code == 422
    assert client.post(f"{API}/projects", json={"title": "x", "aspect_ratio": "4:3"}).status_code == 422
    r = client.post(f"{API}/projects", json={"title": "x", "default_voice_id": "tidak-ada"})
    assert r.status_code == 422 and r.json()["detail"] == "Profil suara tidak ditemukan."


def test_project_not_found(client):
    r = client.get(f"{API}/projects/tidak-ada")
    assert r.status_code == 404 and "Proyek" in r.json()["detail"]


# ---------- parse-script ----------
def test_parse_script_creates_ordered_blocks(client):
    p, blocks = _parsed(client)
    assert [b["order_index"] for b in blocks] == [0, 1, 2]
    assert all(b["audio_hash"] for b in blocks)
    detail = client.get(f"{API}/projects/{p['id']}").json()
    assert [b["raw_text"] for b in detail["blocks"]] == ["Satu kalimat.", "Dua kalimat.", "Tiga kalimat."]


def test_parse_script_replaces_old_blocks(client):
    p, first = _parsed(client)
    r = client.post(f"{API}/projects/{p['id']}/parse-script", json={"raw_script": "Baru saja."})
    assert r.json()["total_blocks"] == 1
    detail = client.get(f"{API}/projects/{p['id']}").json()
    assert len(detail["blocks"]) == 1
    assert detail["blocks"][0]["id"] not in {b["id"] for b in first}


def test_parse_script_validation(client):
    p = _project(client)
    assert client.post(f"{API}/projects/{p['id']}/parse-script", json={"raw_script": ""}).status_code == 422
    assert client.post(f"{API}/projects/nope/parse-script", json={"raw_script": "Halo."}).status_code == 404


# ---------- PATCH block ----------
def test_patch_text_changes_normalized_and_hash(client):
    _, blocks = _parsed(client, "Harga naik.")
    b = blocks[0]
    r = client.patch(f"{API}/blocks/{b['id']}", json={"raw_text": "Harga Rp150.000."})
    assert r.status_code == 200
    out = r.json()
    assert out["normalized_text"] == "Harga seratus lima puluh ribu rupiah."
    assert out["audio_hash"] != b["audio_hash"]


def test_patch_speed_changes_hash_not_normalized(client):
    _, blocks = _parsed(client, "Halo dunia.")
    b = blocks[0]
    out = client.patch(f"{API}/blocks/{b['id']}", json={"speech_speed": 1.2}).json()
    assert out["audio_hash"] != b["audio_hash"]
    assert out["normalized_text"] == b["normalized_text"]


def test_patch_pause_does_not_change_hash(client):
    _, blocks = _parsed(client, "Halo dunia.")
    b = blocks[0]
    out = client.patch(f"{API}/blocks/{b['id']}", json={"pause_after_ms": 900}).json()
    assert out["pause_after_ms"] == 900 and out["audio_hash"] == b["audio_hash"]


def test_patch_keeps_active_audio_id(client, db):
    from app.models.database import SceneBlock

    _, blocks = _parsed(client, "Halo dunia.")
    blk = db.get(SceneBlock, blocks[0]["id"])
    blk.active_audio_id = "aset-lama"
    db.commit()
    out = client.patch(f"{API}/blocks/{blocks[0]['id']}", json={"raw_text": "Teks baru."}).json()
    assert out["active_audio_id"] == "aset-lama"


@pytest.mark.parametrize(
    "body",
    [{"speech_speed": 0.5}, {"speech_speed": 2.0}, {"pause_after_ms": -1}, {"pause_after_ms": 10001}, {"raw_text": "   "}],
)
def test_patch_validation_422(client, body):
    _, blocks = _parsed(client, "Halo dunia.")
    assert client.patch(f"{API}/blocks/{blocks[0]['id']}", json=body).status_code == 422


def test_patch_unknown_block_and_voice(client):
    assert client.patch(f"{API}/blocks/nope", json={"speech_speed": 1.0}).status_code == 404
    _, blocks = _parsed(client, "Halo dunia.")
    r = client.patch(f"{API}/blocks/{blocks[0]['id']}", json={"voice_profile_id": "nope"})
    assert r.status_code == 422


def test_patch_voice_changes_hash_and_null_resets(client, db):
    voice = _make_voice(db)
    _, blocks = _parsed(client, "Halo dunia.")
    b = blocks[0]
    with_voice = client.patch(f"{API}/blocks/{b['id']}", json={"voice_profile_id": voice}).json()
    assert with_voice["audio_hash"] != b["audio_hash"]
    reset = client.patch(f"{API}/blocks/{b['id']}", json={"voice_profile_id": None}).json()
    assert reset["voice_profile_id"] is None and reset["audio_hash"] == b["audio_hash"]


# ---------- PATCH project ----------
def test_patch_project_voice_and_seed_recompute_all_hashes(client, db):
    voice = _make_voice(db)
    p, blocks = _parsed(client)
    before = {b["id"]: b["audio_hash"] for b in blocks}

    r = client.patch(f"{API}/projects/{p['id']}", json={"default_voice_id": voice})
    assert r.status_code == 200
    after_voice = {b["id"]: b["audio_hash"] for b in client.get(f"{API}/projects/{p['id']}").json()["blocks"]}
    assert all(after_voice[i] != before[i] for i in before)

    client.patch(f"{API}/projects/{p['id']}", json={"global_seed": 7})
    after_seed = {b["id"]: b["audio_hash"] for b in client.get(f"{API}/projects/{p['id']}").json()["blocks"]}
    assert all(after_seed[i] != after_voice[i] for i in before)


def test_patch_project_title_only_keeps_hashes(client):
    p, blocks = _parsed(client)
    client.patch(f"{API}/projects/{p['id']}", json={"title": "Judul Baru"})
    again = client.get(f"{API}/projects/{p['id']}").json()
    assert again["title"] == "Judul Baru"
    assert [b["audio_hash"] for b in again["blocks"]] == [b["audio_hash"] for b in blocks]


def test_patch_project_invalid_voice(client):
    p = _project(client)
    assert client.patch(f"{API}/projects/{p['id']}", json={"default_voice_id": "nope"}).status_code == 422


# ---------- DELETE ----------
def test_delete_block_reindexes(client):
    p, blocks = _parsed(client)
    assert client.delete(f"{API}/blocks/{blocks[1]['id']}").status_code == 204
    remaining = client.get(f"{API}/projects/{p['id']}").json()["blocks"]
    assert [b["order_index"] for b in remaining] == [0, 1]
    assert [b["raw_text"] for b in remaining] == ["Satu kalimat.", "Tiga kalimat."]
    assert client.delete(f"{API}/blocks/{blocks[1]['id']}").status_code == 404


# ---------- split / merge ----------
def test_split_block(client):
    p, blocks = _parsed(client, "Aku suka makan nasi. Dia suka minum teh.")
    # dua kalimat → 2 blok; pecah blok pertama di tengah
    first = blocks[0]
    r = client.post(f"{API}/blocks/{first['id']}/split", json={"position": 8})
    assert r.status_code == 200
    left, right = r.json()["blocks"]
    assert left["raw_text"] == "Aku suka" and right["raw_text"] == "makan nasi."
    detail = client.get(f"{API}/projects/{p['id']}").json()["blocks"]
    assert [b["order_index"] for b in detail] == [0, 1, 2]
    assert [b["raw_text"] for b in detail] == ["Aku suka", "makan nasi.", "Dia suka minum teh."]
    assert left["audio_hash"] != first["audio_hash"]


def test_split_invalid_position(client):
    _, blocks = _parsed(client, "Halo dunia.")
    bid = blocks[0]["id"]
    assert client.post(f"{API}/blocks/{bid}/split", json={"position": 0}).status_code == 422
    assert client.post(f"{API}/blocks/{bid}/split", json={"position": 999}).status_code == 422


def test_merge_adjacent_blocks(client):
    p, blocks = _parsed(client)
    r = client.post(f"{API}/blocks/merge", json={"block_ids": [blocks[0]["id"], blocks[1]["id"]]})
    assert r.status_code == 200
    merged = r.json()
    assert merged["raw_text"] == "Satu kalimat. Dua kalimat."
    assert merged["pause_after_ms"] == blocks[1]["pause_after_ms"]
    detail = client.get(f"{API}/projects/{p['id']}").json()["blocks"]
    assert [b["order_index"] for b in detail] == [0, 1]
    assert detail[1]["raw_text"] == "Tiga kalimat."


def test_merge_rejects_non_adjacent_and_cross_project(client):
    p, blocks = _parsed(client)
    r = client.post(f"{API}/blocks/merge", json={"block_ids": [blocks[0]["id"], blocks[2]["id"]]})
    assert r.status_code == 422 and "bersebelahan" in r.json()["detail"]
    _, other = _parsed(client)
    r = client.post(f"{API}/blocks/merge", json={"block_ids": [blocks[0]["id"], other[0]["id"]]})
    assert r.status_code == 422
    assert client.post(f"{API}/blocks/merge", json={"block_ids": [blocks[0]["id"]]}).status_code == 422


def test_openapi_lists_all_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    for p in [
        "/api/v1/projects",
        "/api/v1/projects/{project_id}",
        "/api/v1/projects/{project_id}/parse-script",
        "/api/v1/blocks/{block_id}",
        "/api/v1/blocks/{block_id}/split",
        "/api/v1/blocks/merge",
    ]:
        assert p in paths, p


# ---------- daftar proyek (untuk UI) ----------
def test_list_projects_newest_first_with_block_count(client):
    assert client.get(f"{API}/projects").json() == []
    a = _project(client, title="Pertama")
    b = _project(client, title="Kedua")
    client.post(f"{API}/projects/{a['id']}/parse-script", json={"raw_script": "Satu. Dua. Tiga."})
    rows = client.get(f"{API}/projects").json()
    assert [r["title"] for r in rows] == ["Kedua", "Pertama"]
    by_id = {r["id"]: r for r in rows}
    assert by_id[a["id"]]["block_count"] == 3 and by_id[b["id"]]["block_count"] == 0
    assert set(rows[0]) >= {"id", "title", "aspect_ratio", "default_voice_id", "created_at", "updated_at", "block_count"}
