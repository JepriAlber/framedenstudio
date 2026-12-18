import json
import sys
import types

import fakeredis
import pytest
import soundfile as sf

import worker
from adapters.mock_tts import MockTTSAdapter
from job_protocol import (
    enqueue_job,
    job_key,
    parse_job,
    JobProtocolError,
    resolve_storage_path,
    PathOutsideStorageError,
)

QUEUE = "queue:audio"


@pytest.fixture
def r():
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture
def root(tmp_path):
    (tmp_path / "voice_samples").mkdir()
    return tmp_path


def make_job(job_id, text="halo dunia", out=None, **over):
    job = {
        "job_id": job_id,
        "type": "synthesize_block",
        "engine_type": "gpt_sovits",
        "text": text,
        "reference_audio_path": "voice_samples/ref.wav",
        "reference_text": "transkrip",
        "embedding_path": None,
        "speed": 1.0,
        "seed": 42,
        "output_wav_path": out or f"assets/audio/{job_id}.wav",
    }
    job.update(over)
    return job


def provider(_engine):
    return MockTTSAdapter()


def status(r, job_id):
    return r.hgetall(job_key(job_id))


# ---------- protocol ----------
def test_parse_job_errors():
    with pytest.raises(JobProtocolError):
        parse_job("{bukan json")
    with pytest.raises(JobProtocolError):
        parse_job("[1, 2]")
    with pytest.raises(JobProtocolError, match="text"):
        parse_job(json.dumps({"job_id": "x"}))
    assert parse_job(json.dumps(make_job("ok")).encode())["job_id"] == "ok"


def test_resolve_storage_path(tmp_path):
    assert resolve_storage_path(tmp_path, "a/b.wav").parent.name == "a"
    with pytest.raises(PathOutsideStorageError):
        resolve_storage_path(tmp_path, "../../etc/x")


def test_enqueue_writes_queued_status(r):
    enqueue_job(r, make_job("j1"), queue=QUEUE)
    assert status(r, "j1")["status"] == "queued"
    assert r.llen(QUEUE) == 1
    assert 0 < r.ttl(job_key("j1")) <= 24 * 3600


# ---------- worker ----------
def test_empty_queue_returns_false(r, root):
    assert worker.process_one(r, provider, timeout=1, queue=QUEUE, root=root) is False


def test_processes_three_jobs_in_order(r, root):
    for i in range(3):
        enqueue_job(r, make_job(f"j{i}", text="kata " * (i + 1)), queue=QUEUE)

    for _ in range(3):
        assert worker.process_one(r, provider, timeout=1, queue=QUEUE, root=root) is True
    assert worker.process_one(r, provider, timeout=1, queue=QUEUE, root=root) is False

    for i in range(3):
        st = status(r, f"j{i}")
        assert st["status"] == "done" and st["error"] == ""
        wav = root / "assets" / "audio" / f"j{i}.wav"
        assert wav.exists()
        assert int(st["duration_ms"]) == round(sf.info(str(wav)).duration * 1000)
        assert int(st["updated_at"]) > 0


def test_fifo_order(r, root):
    order = []

    class Spy(MockTTSAdapter):
        def synthesize(self, text, *a, **k):
            order.append(text)
            return super().synthesize(text, *a, **k)

    for t in ("pertama", "kedua", "ketiga"):
        enqueue_job(r, make_job(t, text=t), queue=QUEUE)
    for _ in range(3):
        worker.process_one(r, lambda e: Spy(), timeout=1, queue=QUEUE, root=root)
    assert order == ["pertama", "kedua", "ketiga"]


def test_failed_job_does_not_stop_next(r, root):
    class Boom(MockTTSAdapter):
        def synthesize(self, text, *a, **k):
            if text == "rusak":
                raise RuntimeError("model meledak")
            return super().synthesize(text, *a, **k)

    enqueue_job(r, make_job("bad", text="rusak"), queue=QUEUE)
    enqueue_job(r, make_job("good", text="aman"), queue=QUEUE)

    worker.process_one(r, lambda e: Boom(), timeout=1, queue=QUEUE, root=root)
    worker.process_one(r, lambda e: Boom(), timeout=1, queue=QUEUE, root=root)

    assert status(r, "bad")["status"] == "failed"
    assert "model meledak" in status(r, "bad")["error"]
    assert status(r, "good")["status"] == "done"


def test_broken_json_does_not_crash(r, root):
    r.lpush(QUEUE, "{ini bukan json")
    r.lpush(QUEUE, json.dumps({"job_id": "tanpa-field"}))
    enqueue_job(r, make_job("after"), queue=QUEUE)

    assert worker.process_one(r, provider, timeout=1, queue=QUEUE, root=root) is True  # item rusak dibuang
    assert worker.process_one(r, provider, timeout=1, queue=QUEUE, root=root) is True  # field hilang
    assert worker.process_one(r, provider, timeout=1, queue=QUEUE, root=root) is True
    assert status(r, "after")["status"] == "done"


@pytest.mark.parametrize(
    "over",
    [
        {"output_wav_path": "../../etc/x.wav"},
        {"reference_audio_path": "../../../rahasia.wav"},
        {"embedding_path": "../e.npy"},
        {"output_wav_path": "/etc/passwd"},
    ],
)
def test_path_traversal_rejected(r, root, over):
    enqueue_job(r, make_job("evil", **over), queue=QUEUE)
    worker.process_one(r, provider, timeout=1, queue=QUEUE, root=root)
    st = status(r, "evil")
    assert st["status"] == "failed"
    assert "di luar STORAGE_DIR" in st["error"]
    assert not (root.parent / "etc").exists()


def test_adapter_receives_resolved_absolute_paths(r, root):
    seen = {}

    class Spy(MockTTSAdapter):
        def synthesize(self, text, reference_audio_path, reference_text, output_wav_path,
                       speed=1.0, embedding_path=None, seed=None):
            seen.update(ref=reference_audio_path, out=output_wav_path, speed=speed, seed=seed)
            return super().synthesize(text, reference_audio_path, reference_text, output_wav_path,
                                      speed, embedding_path, seed)

    enqueue_job(r, make_job("p1", speed=1.25, seed=777), queue=QUEUE)
    worker.process_one(r, lambda e: Spy(), timeout=1, queue=QUEUE, root=root)
    assert seen["ref"].is_absolute() and seen["out"].is_absolute()
    assert seen["ref"] == (root / "voice_samples" / "ref.wav").resolve()
    assert seen["speed"] == 1.25
    assert seen["seed"] == 777  # seed dari job sampai ke adapter


def test_gpu_cache_cleared_only_if_torch_loaded(r, root, monkeypatch):
    calls = []
    fake_torch = types.SimpleNamespace(
        cuda=types.SimpleNamespace(is_available=lambda: True, empty_cache=lambda: calls.append(1))
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    enqueue_job(r, make_job("g1"), queue=QUEUE)
    worker.process_one(r, provider, timeout=1, queue=QUEUE, root=root)
    assert calls == [1]

    monkeypatch.delitem(sys.modules, "torch")
    enqueue_job(r, make_job("g2"), queue=QUEUE)
    worker.process_one(r, provider, timeout=1, queue=QUEUE, root=root)
    assert calls == [1]  # tanpa torch: tidak ada pemanggilan, tidak error


def test_redis_client_socket_timeout_exceeds_brpop_timeout():
    client = worker.make_redis_client("redis://localhost:6379/0", brpop_timeout=5)
    kwargs = client.connection_pool.connection_kwargs
    assert kwargs["socket_timeout"] > 5
    assert kwargs["protocol"] == 2


def test_run_loop_survives_redis_errors_and_keeps_processing(r, root, monkeypatch):
    import redis as redis_lib

    enqueue_job(r, make_job("after-outage"), queue=QUEUE)
    calls = {"n": 0}
    real_brpop = r.brpop

    def flaky_brpop(*a, **k):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise redis_lib.exceptions.ConnectionError("putus")
        return real_brpop(*a, **k)

    monkeypatch.setattr(r, "brpop", flaky_brpop)
    monkeypatch.setenv("STORAGE_DIR", str(root))
    monkeypatch.setenv("QUEUE_AUDIO", QUEUE)
    sleeps = []
    monkeypatch.setattr(worker.time, "sleep", lambda s: sleeps.append(s))

    worker.run_loop(r, provider, should_stop=lambda: calls["n"] >= 3, timeout=1, backoff_s=0.5)

    assert sleeps == [0.5, 0.5]  # dua kali error -> dua kali jeda, tidak crash
    assert status(r, "after-outage")["status"] == "done"


@pytest.mark.skipif(not __import__("os").getenv("REDIS_TEST_URL"), reason="set REDIS_TEST_URL untuk uji Redis asli")
def test_real_redis_idle_brpop_does_not_raise(root):
    """Regresi: BRPOP idle di Redis asli pernah melempar TimeoutError (fakeredis tidak mensimulasikannya)."""
    import os

    client = worker.make_redis_client(os.environ["REDIS_TEST_URL"], brpop_timeout=2)
    client.delete("queue:test-idle")
    assert worker.process_one(client, provider, timeout=2, queue="queue:test-idle", root=root) is False


def test_no_toplevel_torch_import():
    import ast
    from pathlib import Path

    base = Path(worker.__file__).parent
    for f in [base / "worker.py", base / "job_protocol.py", *(base / "adapters").glob("*.py")]:
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in tree.body:  # hanya tingkat atas modul
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            assert not any(n.split(".")[0] == "torch" for n in names), f"{f.name} mengimpor torch di tingkat atas"


# ---------- QA-07: antrean 15 permintaan, satu GPU ----------
def test_qa07_fifteen_jobs_run_one_at_a_time_in_order(r, root, monkeypatch):
    """15 job sekaligus: tidak pernah ada dua job aktif bersamaan, urutan FIFO, OOM satu job tidak menghentikan antrean."""
    active, peak, order, freed = [0], [0], [], []

    class Spy(MockTTSAdapter):
        def synthesize(self, text, *a, **k):
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            order.append(text)
            try:
                if text == "kalimat-07":
                    raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
                return super().synthesize(text, *a, **k)
            finally:
                active[0] -= 1

    fake_torch = types.SimpleNamespace(
        cuda=types.SimpleNamespace(is_available=lambda: True, empty_cache=lambda: freed.append(1))
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    names = [f"kalimat-{i:02d}" for i in range(15)]
    for n in names:
        enqueue_job(r, make_job(n, text=n), queue=QUEUE)
    assert r.llen(QUEUE) == 15

    handled = 0
    while worker.process_one(r, lambda e: Spy(), timeout=1, queue=QUEUE, root=root):
        handled += 1

    assert handled == 15 and r.llen(QUEUE) == 0
    assert peak[0] == 1  # tidak pernah ada dua sintesis berjalan bersamaan
    assert order == names  # FIFO
    assert len(freed) == 15  # cache CUDA dilepas setelah SETIAP job, termasuk yang gagal

    states = {n: status(r, n) for n in names}
    assert states["kalimat-07"]["status"] == "failed" and "out of memory" in states["kalimat-07"]["error"]
    assert all(s["status"] == "done" for n, s in states.items() if n != "kalimat-07")


# ---------- pengumuman mode worker ----------
def test_announce_publishes_backend_with_expiry(r, monkeypatch):
    monkeypatch.setenv("TTS_BACKEND", "mock")
    worker.announce(r)
    assert json.loads(r.get(worker.WORKER_INFO_KEY))["backend"] == "mock"
    assert 0 < r.ttl(worker.WORKER_INFO_KEY) <= worker.WORKER_INFO_TTL_S
    assert worker.WORKER_INFO_TTL_S > worker.BRPOP_TIMEOUT_S  # tetap "online" selama menunggu job


def test_announce_reports_real_backend(r, monkeypatch):
    monkeypatch.setenv("TTS_BACKEND", "REAL")
    worker.announce(r)
    assert json.loads(r.get(worker.WORKER_INFO_KEY))["backend"] == "real"


def test_announce_survives_redis_error():
    import redis as redis_lib

    class Broken:
        def set(self, *a, **k):
            raise redis_lib.exceptions.ConnectionError("putus")

    worker.announce(Broken())  # tidak boleh melempar
