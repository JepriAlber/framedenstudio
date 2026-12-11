import json
import uuid

import fakeredis
import numpy as np
import pytest
import redis as redis_lib
import soundfile as sf

from app.core import queue as q
from app.core.config import STORAGE_DIR
from app.main import app
from app.models.database import MediaAsset, VoiceProfile

API = "/api/v1"


# ---------- fixtures & helpers ----------
@pytest.fixture
def r(client):
    fake = fakeredis.FakeRedis(decode_responses=True)
    app.dependency_overrides[q.get_redis] = lambda: fake
    yield fake
    app.dependency_overrides.pop(q.get_redis, None)


@pytest.fixture
def voice_id(db):
    v = VoiceProfile(
        id=str(uuid.uuid4()), name="Suara", engine_type="gpt_sovits",
        reference_audio_path="voice_samples/ref.wav", reference_text="transkrip referensi",
    )
    db.add(v)
    db.commit()
    return v.id


def make_project(client, script, voice=None):
    p = client.post(f"{API}/projects", json={"title": "Uji", "default_voice_id": voice}).json()
    blocks = client.post(f"{API}/projects/{p['id']}/parse-script", json={"raw_script": script}).json()["blocks"]
    return p, blocks


def queued_jobs(r):
    return [json.loads(x) for x in r.lrange(q.queue_name(), 0, -1)]


def finish_job(r, job_id, ok=True, write_file=True, duration_s=1.5):
    """Meniru worker: tulis WAV di path output lalu set status job."""
    job = r.hgetall(q.job_key(job_id))
    if ok:
        if write_file:
            path = STORAGE_DIR / job["output_wav_path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(path), np.zeros(int(24000 * duration_s)), 24000, subtype="PCM_16")
        r.hset(q.job_key(job_id), mapping={"status": "done", "duration_ms": str(int(duration_s * 1000)), "error": ""})
    else:
        r.hset(q.job_key(job_id), mapping={"status": "failed", "error": "model meledak"})


def render_and_finalize(client, r, block_id):
    res = client.post(f"{API}/blocks/{block_id}/synthesize-audio")
    assert res.status_code == 202, res.text
    job_id = res.json()["job_id"]
    finish_job(r, job_id)
    assert client.get(f"{API}/jobs/{job_id}").json()["status"] == "done"
    return job_id


# ---------- cache miss -> enqueue ----------
def test_miss_enqueues_job_matching_protocol(client, r, voice_id):
    p, blocks = make_project(client, "Harga Rp150.000.", voice_id)
    res = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio")
    assert res.status_code == 202
    body = res.json()
    assert body["status"] == "queued" and body["job_id"]

    (job,) = queued_jobs(r)
    assert job["job_id"] == body["job_id"]
    assert job["type"] == "synthesize_block"
    assert job["engine_type"] == "gpt_sovits"
    assert job["text"] == "Harga seratus lima puluh ribu rupiah."
    assert job["reference_audio_path"] == "voice_samples/ref.wav"
    assert job["reference_text"] == "transkrip referensi"
    assert job["speed"] == 1.0 and job["seed"] == 42
    assert job["output_wav_path"] == f"assets/audio/{blocks[0]['id']}_{blocks[0]['audio_hash'][:12]}.wav"
    assert not job["output_wav_path"].startswith(("/", "C:")) and ".." not in job["output_wav_path"]
    assert r.hget(q.job_key(job["job_id"]), "status") == "queued"


def test_block_voice_overrides_project_voice(client, r, voice_id, db):
    other = VoiceProfile(id=str(uuid.uuid4()), name="Lain", engine_type="openvoice",
                         reference_audio_path="voice_samples/lain.wav", reference_text="lain")
    db.add(other)
    db.commit()
    _, blocks = make_project(client, "Halo.", voice_id)
    client.patch(f"{API}/blocks/{blocks[0]['id']}", json={"voice_profile_id": other.id})
    client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio")
    (job,) = queued_jobs(r)
    assert job["engine_type"] == "openvoice" and job["reference_audio_path"] == "voice_samples/lain.wav"


def test_no_voice_422(client, r):
    _, blocks = make_project(client, "Halo.")
    res = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio")
    assert res.status_code == 422 and res.json()["detail"] == "Proyek belum memiliki profil suara."
    assert queued_jobs(r) == []


def test_unknown_block_404(client, r):
    assert client.post(f"{API}/blocks/nope/synthesize-audio").status_code == 404


# ---------- finalisasi + cache hit ----------
def test_finalize_then_cache_hit(client, r, voice_id, db):
    _, blocks = make_project(client, "Halo dunia.", voice_id)
    render_and_finalize(client, r, blocks[0]["id"])
    r.delete(q.queue_name())

    res = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio")
    assert res.status_code == 200
    assert res.json()["status"] == "cached" and res.json()["asset_id"]
    assert queued_jobs(r) == []  # tidak enqueue

    asset = db.query(MediaAsset).one()
    assert asset.asset_type == "audio" and asset.duration_ms == 1500
    assert asset.file_path == f"assets/audio/{blocks[0]['id']}_{blocks[0]['audio_hash'][:12]}.wav"
    assert asset.metadata_json["audio_hash"] == blocks[0]["audio_hash"]


def test_finalize_is_idempotent(client, r, voice_id, db):
    _, blocks = make_project(client, "Halo dunia.", voice_id)
    job_id = render_and_finalize(client, r, blocks[0]["id"])
    first = client.get(f"{API}/jobs/{job_id}").json()
    second = client.get(f"{API}/jobs/{job_id}").json()
    assert first["asset_id"] == second["asset_id"]
    assert db.query(MediaAsset).count() == 1


def test_job_status_progression_and_404(client, r, voice_id):
    _, blocks = make_project(client, "Halo dunia.", voice_id)
    job_id = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio").json()["job_id"]
    assert client.get(f"{API}/jobs/{job_id}").json()["status"] == "queued"
    r.hset(q.job_key(job_id), "status", "running")
    assert client.get(f"{API}/jobs/{job_id}").json()["status"] == "running"
    assert client.get(f"{API}/jobs/tidak-ada").status_code == 404


def test_failed_job_reported_and_can_be_retried(client, r, voice_id):
    p, blocks = make_project(client, "Halo dunia.", voice_id)
    job_id = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio").json()["job_id"]
    finish_job(r, job_id, ok=False)
    out = client.get(f"{API}/jobs/{job_id}").json()
    assert out["status"] == "failed" and out["error"] == "model meledak"
    assert client.get(f"{API}/projects/{p['id']}/synthesis-status").json()["failed"] == 1

    retry = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio")
    assert retry.status_code == 202 and retry.json()["job_id"] != job_id


def test_done_but_file_missing_reported_as_failed(client, r, voice_id, db):
    _, blocks = make_project(client, "Halo dunia.", voice_id)
    job_id = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio").json()["job_id"]
    finish_job(r, job_id, write_file=False)
    out = client.get(f"{API}/jobs/{job_id}").json()
    assert out["status"] == "failed" and "tidak ditemukan" in out["error"]
    assert db.query(MediaAsset).count() == 0


def test_deleted_audio_file_invalidates_cache(client, r, voice_id, db):
    _, blocks = make_project(client, "Halo dunia.", voice_id)
    render_and_finalize(client, r, blocks[0]["id"])
    (STORAGE_DIR / db.query(MediaAsset).one().file_path).unlink()
    res = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio")
    assert res.status_code == 202 and res.json()["status"] == "queued"


# ---------- invalidasi cache ----------
def test_speed_change_is_cache_miss(client, r, voice_id):
    _, blocks = make_project(client, "Halo dunia.", voice_id)
    render_and_finalize(client, r, blocks[0]["id"])
    client.patch(f"{API}/blocks/{blocks[0]['id']}", json={"speech_speed": 1.25})
    res = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio")
    assert res.status_code == 202
    assert queued_jobs(r)[0]["speed"] == 1.25


def test_force_enqueues_even_when_cached(client, r, voice_id):
    _, blocks = make_project(client, "Halo dunia.", voice_id)
    render_and_finalize(client, r, blocks[0]["id"])
    r.delete(q.queue_name())
    res = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio?force=true")
    assert res.status_code == 202 and res.json()["status"] == "queued"
    assert len(queued_jobs(r)) == 1


def test_seed_change_is_cache_miss(client, r, voice_id):
    p, blocks = make_project(client, "Halo dunia.", voice_id)
    render_and_finalize(client, r, blocks[0]["id"])
    client.patch(f"{API}/projects/{p['id']}", json={"global_seed": 7})
    res = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio")
    assert res.status_code == 202
    assert queued_jobs(r)[0]["seed"] == 7


def test_cache_is_shared_across_blocks_with_same_hash(client, r, voice_id):
    _, blocks = make_project(client, "Halo. Halo.", voice_id)
    assert blocks[0]["audio_hash"] == blocks[1]["audio_hash"]
    render_and_finalize(client, r, blocks[0]["id"])
    r.delete(q.queue_name())
    res = client.post(f"{API}/blocks/{blocks[1]['id']}/synthesize-audio")
    assert res.status_code == 200 and res.json()["status"] == "cached"
    assert queued_jobs(r) == []


# ---------- QA-04 ----------
def test_qa04_edit_one_of_five_renders_only_one(client, r, voice_id):
    p, blocks = make_project(
        client, "Kalimat satu. Kalimat dua. Kalimat tiga. Kalimat empat. Kalimat lima.", voice_id
    )
    first = client.post(f"{API}/projects/{p['id']}/synthesize-all").json()
    assert first["queued"] == 5 and first["cached"] == 0
    for item in first["jobs"]:
        finish_job(r, item["job_id"])
        client.get(f"{API}/jobs/{item['job_id']}")
    r.delete(q.queue_name())

    client.patch(f"{API}/blocks/{blocks[2]['id']}", json={"raw_text": "Kalimat tiga sudah diedit."})
    second = client.post(f"{API}/projects/{p['id']}/synthesize-all").json()
    assert second["queued"] == 1 and second["cached"] == 4
    assert [j["block_id"] for j in second["jobs"]] == [blocks[2]["id"]]
    assert len(queued_jobs(r)) == 1


def test_synthesize_all_does_not_duplicate_inflight_jobs(client, r, voice_id):
    p, _ = make_project(client, "Satu dua. Tiga empat.", voice_id)
    first = client.post(f"{API}/projects/{p['id']}/synthesize-all").json()
    assert first["queued"] == 2
    second = client.post(f"{API}/projects/{p['id']}/synthesize-all").json()
    assert second["queued"] == 0 and second["in_progress"] == 2
    assert len(queued_jobs(r)) == 2  # tidak bertambah
    assert {j["job_id"] for j in second["jobs"]} == {j["job_id"] for j in first["jobs"]}


def test_synthesize_all_without_voice_enqueues_nothing(client, r):
    p, _ = make_project(client, "Satu dua. Tiga empat.")
    res = client.post(f"{API}/projects/{p['id']}/synthesize-all")
    assert res.status_code == 422
    assert queued_jobs(r) == []


def test_synthesize_all_unknown_project_404(client, r):
    assert client.post(f"{API}/projects/nope/synthesize-all").status_code == 404


# ---------- hasil basi ----------
def test_stale_result_does_not_override_edited_block(client, r, voice_id):
    p, blocks = make_project(client, "Halo dunia.", voice_id)
    bid = blocks[0]["id"]
    job_id = client.post(f"{API}/blocks/{bid}/synthesize-audio").json()["job_id"]
    client.patch(f"{API}/blocks/{bid}", json={"raw_text": "Teks sudah berubah."})  # edit saat job berjalan
    finish_job(r, job_id)
    out = client.get(f"{API}/jobs/{job_id}").json()
    assert out["status"] == "done" and out["asset_id"]  # aset tetap tercatat (berguna sebagai cache)

    detail = client.get(f"{API}/projects/{p['id']}").json()["blocks"][0]
    assert detail["active_audio_id"] != out["asset_id"]
    assert client.get(f"{API}/projects/{p['id']}/synthesis-status").json()["ready"] == 0


# ---------- synthesis-status ----------
def counts(body):
    return {k: body[k] for k in ("total", "ready", "queued", "failed", "missing")}


def test_synthesis_status_counts(client, r, voice_id):
    p, blocks = make_project(client, "Satu dua. Tiga empat. Lima enam.", voice_id)
    url = f"{API}/projects/{p['id']}/synthesis-status"
    assert counts(client.get(url).json()) == {"total": 3, "ready": 0, "queued": 0, "failed": 0, "missing": 3}

    j0 = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio").json()["job_id"]
    j1 = client.post(f"{API}/blocks/{blocks[1]['id']}/synthesize-audio").json()["job_id"]
    assert counts(client.get(url).json()) == {"total": 3, "ready": 0, "queued": 2, "failed": 0, "missing": 1}

    finish_job(r, j0)
    client.get(f"{API}/jobs/{j0}")
    finish_job(r, j1, ok=False)
    assert counts(client.get(url).json()) == {"total": 3, "ready": 1, "queued": 0, "failed": 1, "missing": 1}


# ---------- ketahanan ----------
def test_redis_down_returns_503(client, voice_id):
    class Dead:
        def __getattr__(self, name):
            def boom(*a, **k):
                raise redis_lib.exceptions.ConnectionError("Redis mati")
            return boom

    app.dependency_overrides[q.get_redis] = lambda: Dead()
    try:
        _, blocks = make_project(client, "Halo dunia.", voice_id)
        res = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio")
        assert res.status_code == 503 and res.json()["detail"] == "Antrean tidak tersedia."
        assert client.get(f"{API}/jobs/x").status_code == 503
    finally:
        app.dependency_overrides.pop(q.get_redis, None)


def test_responses_never_expose_absolute_paths(client, r, voice_id):
    p, blocks = make_project(client, "Halo dunia.", voice_id)
    texts = [client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio").text]
    job_id = json.loads(texts[0])["job_id"]
    finish_job(r, job_id)
    texts.append(client.get(f"{API}/jobs/{job_id}").text)
    texts.append(client.get(f"{API}/projects/{p['id']}").text)
    texts.append(client.get(f"{API}/projects/{p['id']}/synthesis-status").text)
    root = str(STORAGE_DIR).replace("\\", "/")
    for t in texts:
        assert root not in t.replace("\\\\", "/").replace("\\", "/")
        assert "reference_audio_path" not in t


def test_status_lists_per_block_states_in_order(client, r, voice_id):
    p, blocks = make_project(client, "Satu dua. Tiga empat. Lima enam.", voice_id)
    url = f"{API}/projects/{p['id']}/synthesis-status"
    j0 = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio").json()["job_id"]
    j1 = client.post(f"{API}/blocks/{blocks[1]['id']}/synthesize-audio").json()["job_id"]
    finish_job(r, j0)
    finish_job(r, j1, ok=False)

    body = client.get(url).json()
    assert [b["block_id"] for b in body["blocks"]] == [b["id"] for b in blocks]
    ready, failed, missing = body["blocks"]
    assert ready["state"] == "ready" and ready["asset_id"] and ready["duration_ms"] == 1500
    assert failed["state"] == "failed" and failed["error"] == "model meledak" and failed["job_id"] == j1
    assert missing["state"] == "missing" and missing["asset_id"] is None


def test_status_finalizes_done_jobs_without_polling_jobs_endpoint(client, r, voice_id, db):
    """Klien (UI) cukup memanggil synthesis-status; job `done` langsung menjadi `ready`."""
    p, blocks = make_project(client, "Satu dua.", voice_id)
    jid = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio").json()["job_id"]
    url = f"{API}/projects/{p['id']}/synthesis-status"
    assert client.get(url).json()["blocks"][0]["state"] == "queued"
    finish_job(r, jid)  # worker selesai, tetapi GET /jobs/{id} TIDAK dipanggil

    body = client.get(url).json()
    assert body["blocks"][0]["state"] == "ready" and body["ready"] == 1
    assert client.get(url).json()["blocks"][0]["asset_id"] == body["blocks"][0]["asset_id"]  # idempoten
    assert db.query(MediaAsset).count() == 1
    assert client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio").json()["status"] == "cached"


def test_status_done_but_file_missing_is_failed(client, r, voice_id):
    p, blocks = make_project(client, "Satu dua.", voice_id)
    jid = client.post(f"{API}/blocks/{blocks[0]['id']}/synthesize-audio").json()["job_id"]
    finish_job(r, jid, write_file=False)
    st = client.get(f"{API}/projects/{p['id']}/synthesis-status").json()["blocks"][0]
    assert st["state"] == "failed" and "tidak ditemukan" in st["error"]


def test_status_after_edit_marks_block_missing_again(client, r, voice_id):
    p, blocks = make_project(client, "Satu dua.", voice_id)
    render_and_finalize(client, r, blocks[0]["id"])
    client.patch(f"{API}/blocks/{blocks[0]['id']}", json={"raw_text": "Teks baru sekali."})
    assert client.get(f"{API}/projects/{p['id']}/synthesis-status").json()["blocks"][0]["state"] == "missing"
