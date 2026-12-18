"""Tes server VoxCPM + adapter klien jarak jauh. Model asli diganti tiruan; HTTP-nya sungguhan (TestClient)."""
import sys
import threading
import time
import types

import httpx
import numpy as np
import pytest
import soundfile as sf

pytest.importorskip("fastapi")
pytest.importorskip("multipart")
from fastapi.testclient import TestClient  # noqa: E402

import voxcpm_server  # noqa: E402
from adapters import registry  # noqa: E402
from adapters.base_tts import BaseTTSAdapter  # noqa: E402
from adapters.voxcpm import TTSEngineError, VoxCPMAdapter  # noqa: E402
from adapters.voxcpm_remote import VoxCPMRemoteAdapter  # noqa: E402

TOKEN = "token-uji-yang-cukup-panjang-123"
SR = 24000


class FakeEngine(BaseTTSAdapter):
    """Pengganti VoxCPMAdapter di sisi server: mencatat panggilan, bisa gagal, bisa lambat."""

    def __init__(self):
        self.calls, self.fail, self.delay = [], None, 0.0
        self.active = self.peak = 0
        self._model = object()

    def load_model(self): ...

    def extract_speaker_embedding(self, *a, **k): ...

    def synthesize(self, text, reference_audio_path, reference_text, output_wav_path, speed=1.0, embedding_path=None, seed=None):
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            self.calls.append(dict(text=text, ref_exists=reference_audio_path.exists(), ref_text=reference_text, speed=speed, seed=seed))
            time.sleep(self.delay)
            if self.fail:
                raise self.fail
            t = np.arange(SR) / SR
            sf.write(str(output_wav_path), 0.3 * np.sin(2 * np.pi * 220 * t), SR)
            return output_wav_path
        finally:
            self.active -= 1


@pytest.fixture
def engine():
    return FakeEngine()


@pytest.fixture
def server(engine):
    return TestClient(voxcpm_server.create_app(engine, TOKEN, "openbmb/VoxCPM2"))


@pytest.fixture
def ref(tmp_path):
    p = tmp_path / "ref.wav"
    sf.write(str(p), 0.2 * np.sin(2 * np.pi * 180 * np.arange(SR * 5) / SR), SR)
    return p


def remote(server, token=TOKEN):
    return VoxCPMRemoteAdapter(base_url="http://gpu.test:9890", token=token, client=server)


def post(server, ref, token=TOKEN, **over):
    data = {"text": "Halo dunia.", "reference_text": "transkrip", "speed": "1.0", **over}
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    return server.post("/synthesize", data=data, files={"file": ("r.wav", ref.read_bytes(), "audio/wav")}, headers=headers)


# ---------- server: keamanan ----------
def test_server_refuses_short_or_missing_token(engine):
    for bad in ("", "pendek"):
        with pytest.raises(ValueError, match="VOXCPM_SERVER_TOKEN"):
            voxcpm_server.create_app(engine, bad)


@pytest.mark.parametrize("token", [None, "salah-salah-salah-salah", ""])
def test_synthesize_requires_valid_token(server, engine, ref, token):
    r = post(server, ref, token=token)
    assert r.status_code == 401
    assert engine.calls == []  # tidak ada sintesis tanpa token


def test_non_bearer_scheme_rejected(server, ref):
    r = server.post("/synthesize", data={"text": "a", "reference_text": "b"}, files={"file": ("r.wav", ref.read_bytes())},
                    headers={"Authorization": f"Basic {TOKEN}"})
    assert r.status_code == 401


def test_health_is_open_and_leaks_nothing_sensitive(server):
    r = server.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok", "model": "openbmb/VoxCPM2", "loaded": True}
    assert TOKEN not in r.text


def test_docs_endpoints_disabled(server):
    assert server.get("/docs").status_code == 404 and server.get("/openapi.json").status_code == 404


# ---------- server: perilaku ----------
def test_synthesize_returns_wav_and_passes_arguments(server, engine, ref):
    r = post(server, ref, seed="99", speed="1.25")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert sf.info(__import__("io").BytesIO(r.content)).samplerate == SR
    assert engine.calls == [dict(text="Halo dunia.", ref_exists=True, ref_text="transkrip", speed=1.25, seed=99)]


@pytest.mark.parametrize(
    "over,msg",
    [({"text": "  "}, "Teks"), ({"text": "x" * 2001}, "Teks"), ({"reference_text": " "}, "Transkrip"), ({"speed": "3.0"}, "speed")],
)
def test_invalid_inputs_return_422(server, engine, ref, over, msg):
    r = post(server, ref, **over)
    assert r.status_code == 422 and msg in r.json()["detail"]
    assert engine.calls == []


def test_oversized_reference_rejected_413(server, engine, monkeypatch):
    monkeypatch.setattr(voxcpm_server, "MAX_REFERENCE_BYTES", 1000)
    r = server.post("/synthesize", data={"text": "a", "reference_text": "b"}, files={"file": ("r.wav", b"x" * 5000)},
                    headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 413 and engine.calls == []


def test_engine_error_message_is_returned_as_422(server, engine, ref):
    engine.fail = TTSEngineError("VoxCPM gagal: RuntimeError: CUDA out of memory")
    r = post(server, ref)
    assert r.status_code == 422 and "out of memory" in r.json()["detail"]


def test_unexpected_error_does_not_leak_internals(server, engine, ref):
    engine.fail = KeyError("/home/rahasia/jalur-internal")
    r = post(server, ref)
    assert r.status_code == 500 and "rahasia" not in r.text and "Kesalahan internal" in r.json()["detail"]


def test_concurrent_requests_are_serialized_on_the_gpu(engine, ref):
    engine.delay = 0.05
    app = voxcpm_server.create_app(engine, TOKEN)
    results = []

    def go():
        with TestClient(app) as c:
            results.append(post(c, ref).status_code)

    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results == [200] * 6 and engine.peak == 1  # tidak pernah dua sintesis bersamaan


# ---------- klien jarak jauh (end-to-end lewat HTTP) ----------
def test_remote_end_to_end_writes_valid_wav(server, engine, ref, tmp_path):
    out = tmp_path / "o" / "x.wav"
    result = remote(server).synthesize("Halo dunia.", ref, "  transkrip  ", out, speed=1.1, seed=7)
    assert result == out and sf.info(str(out)).duration == pytest.approx(1.0, abs=0.01)
    assert engine.calls[0]["ref_text"] == "transkrip" and engine.calls[0]["seed"] == 7 and engine.calls[0]["ref_exists"]
    assert not list(tmp_path.rglob("*.part"))


def test_remote_load_model_checks_health(server):
    remote(server).load_model()


def test_remote_wrong_token_gives_clear_error(server, ref, tmp_path):
    with pytest.raises(TTSEngineError, match="menolak token"):
        remote(server, token="salah").synthesize("Halo.", ref, "t", tmp_path / "x.wav")
    assert not (tmp_path / "x.wav").exists()


def test_remote_surfaces_server_engine_error(server, engine, ref, tmp_path):
    engine.fail = TTSEngineError("VoxCPM gagal: CUDA out of memory")
    with pytest.raises(TTSEngineError, match="out of memory"):
        remote(server).synthesize("Halo.", ref, "t", tmp_path / "x.wav")


def test_remote_validates_reference_before_network(ref, tmp_path):
    def boom(request):  # pragma: no cover - tidak boleh dipanggil
        raise AssertionError("tidak boleh ada permintaan jaringan")

    adapter = VoxCPMRemoteAdapter(base_url="http://gpu.test", token="x", client=httpx.Client(transport=httpx.MockTransport(boom)))
    short = tmp_path / "s.wav"
    sf.write(str(short), np.zeros(SR), SR)
    with pytest.raises(TTSEngineError, match="terlalu pendek"):
        adapter.synthesize("Halo.", short, "t", tmp_path / "x.wav")
    with pytest.raises(TTSEngineError, match="Teks kosong"):
        adapter.synthesize(" ", ref, "t", tmp_path / "x.wav")
    with pytest.raises(TTSEngineError, match="Transkrip"):
        adapter.synthesize("Halo.", ref, " ", tmp_path / "x.wav")


@pytest.mark.parametrize(
    "handler,msg",
    [
        (lambda r: httpx.Response(200, content=b"bukan wav"), "bukan audio WAV"),
        (lambda r: httpx.Response(500, json={"detail": "meledak"}), "meledak"),
        (lambda r: httpx.Response(502, text="<html>bad gateway</html>"), "HTTP 502"),
    ],
)
def test_remote_rejects_bad_responses(ref, tmp_path, handler, msg):
    adapter = VoxCPMRemoteAdapter(base_url="http://gpu.test", token="x", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(TTSEngineError, match=msg):
        adapter.synthesize("Halo.", ref, "t", tmp_path / "x.wav")
    assert not (tmp_path / "x.wav").exists() and not list(tmp_path.glob("*.part"))


def test_remote_rejects_silent_audio(ref, tmp_path):
    import io

    buf = io.BytesIO()
    sf.write(buf, np.zeros(SR, dtype=np.float32), SR, format="WAV")
    adapter = VoxCPMRemoteAdapter(base_url="http://gpu.test", token="x",
                                  client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=buf.getvalue()))))
    with pytest.raises(TTSEngineError, match="senyap"):
        adapter.synthesize("Halo.", ref, "t", tmp_path / "x.wav")


@pytest.mark.parametrize("exc,msg", [(httpx.ConnectError("x"), "tidak terjangkau"), (httpx.ReadTimeout("x"), "batas waktu")])
def test_remote_network_failures_are_clear(ref, tmp_path, exc, msg):
    def handler(request):
        raise exc

    adapter = VoxCPMRemoteAdapter(base_url="http://gpu.test", token="x", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(TTSEngineError, match=msg):
        adapter.synthesize("Halo.", ref, "t", tmp_path / "x.wav")


def test_token_is_not_in_error_messages(ref, tmp_path):
    secret = "rahasia-sangat-penting-123"

    def handler(request):
        return httpx.Response(401, json={"detail": "Token tidak valid."})

    adapter = VoxCPMRemoteAdapter(base_url="http://gpu.test", token=secret, client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(TTSEngineError) as err:
        adapter.synthesize("Halo.", ref, "t", tmp_path / "x.wav")
    assert secret not in str(err.value)


@pytest.mark.parametrize("url", ["", "gpu.test:9890", "ftp://gpu.test", "http://"])
def test_remote_requires_full_http_url(url, monkeypatch):
    monkeypatch.delenv("VOXCPM_REMOTE_URL", raising=False)
    with pytest.raises(TTSEngineError, match="URL lengkap"):
        VoxCPMRemoteAdapter(base_url=url, token="x")


def test_remote_requires_token(monkeypatch):
    monkeypatch.delenv("VOXCPM_REMOTE_TOKEN", raising=False)
    with pytest.raises(TTSEngineError, match="VOXCPM_REMOTE_TOKEN"):
        VoxCPMRemoteAdapter(base_url="http://gpu.test")


# ---------- registry ----------
def test_registry_uses_remote_when_url_set(monkeypatch):
    registry.clear_cache()
    monkeypatch.setenv("TTS_BACKEND", "real")
    monkeypatch.setenv("VOXCPM_REMOTE_URL", "http://gpu.test:9890")
    monkeypatch.setenv("VOXCPM_REMOTE_TOKEN", "x")
    monkeypatch.setattr(VoxCPMRemoteAdapter, "load_model", lambda self: None)
    try:
        assert isinstance(registry.get_adapter("voxcpm"), VoxCPMRemoteAdapter)
    finally:
        registry.clear_cache()


def test_registry_uses_local_without_url(monkeypatch):
    registry.clear_cache()
    monkeypatch.setenv("TTS_BACKEND", "real")
    monkeypatch.delenv("VOXCPM_REMOTE_URL", raising=False)
    monkeypatch.setitem(sys.modules, "voxcpm", types.SimpleNamespace(VoxCPM=types.SimpleNamespace(from_pretrained=lambda *a, **k: object())))
    try:
        assert type(registry.get_adapter("voxcpm")) is VoxCPMAdapter
    finally:
        registry.clear_cache()
