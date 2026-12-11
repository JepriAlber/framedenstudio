"""
Unit test adapter GPT-SoVITS dengan server HTTP TIRUAN (httpx.MockTransport) yang meniru kontrak
api_v2.py. Ini TIDAK membuktikan kualitas suara atau bahwa server asli berjalan; itu tugas
scripts/smoke_test_real.py di mesin ber-GPU.
"""
import io
import json

import httpx
import numpy as np
import pytest
import soundfile as sf

from adapters import registry
from adapters.base_tts import BaseTTSAdapter
from adapters.gpt_sovits import GPTSoVITSAdapter, TTSEngineError


def wav_bytes(seconds=1.0, sr=32000) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, 0.3 * np.sin(2 * np.pi * 330 * np.arange(int(seconds * sr)) / sr), sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


@pytest.fixture
def ref(tmp_path):
    p = tmp_path / "ref.wav"
    sf.write(str(p), 0.3 * np.sin(2 * np.pi * 220 * np.arange(24000 * 5) / 24000), 24000)
    return p


def make_adapter(handler, **kw):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GPTSoVITSAdapter(base_url="http://tts.test:9880", client=client, **kw)


class Recorder:
    def __init__(self, respond):
        self.requests = []
        self.respond = respond

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.respond(request)


def ok_audio(_):
    return httpx.Response(200, content=wav_bytes(), headers={"content-type": "audio/wav"})


def test_is_base_adapter():
    assert isinstance(make_adapter(ok_audio), BaseTTSAdapter)


# ---------- synthesize ----------
def test_synthesize_builds_correct_request_and_writes_wav(tmp_path, ref):
    rec = Recorder(ok_audio)
    out = make_adapter(rec).synthesize(
        "Halo dunia", ref, "transkrip referensi", tmp_path / "sub" / "out.wav", speed=1.25, seed=99
    )
    assert out == tmp_path / "sub" / "out.wav" and sf.info(str(out)).duration == pytest.approx(1.0, abs=0.01)

    (req,) = rec.requests
    assert req.method == "POST" and req.url.path == "/tts"
    body = json.loads(req.content)
    assert body["text"] == "Halo dunia"
    assert body["ref_audio_path"] == str(ref.resolve())  # path absolut yang dibaca server
    assert body["prompt_text"] == "transkrip referensi"
    assert body["speed_factor"] == 1.25 and body["seed"] == 99
    assert body["media_type"] == "wav" and body["streaming_mode"] is False
    assert body["text_lang"] == body["prompt_lang"] == "en"  # default; 'id' tidak didukung server
    assert body["top_k"] == 15 and body["top_p"] == 1.0 and body["temperature"] == 1.0


def test_no_seed_means_random_minus_one(tmp_path, ref):
    rec = Recorder(ok_audio)
    make_adapter(rec).synthesize("Halo", ref, "x", tmp_path / "o.wav")
    assert json.loads(rec.requests[0].content)["seed"] == -1


def test_inference_params_come_from_env(tmp_path, ref, monkeypatch):
    monkeypatch.setenv("GPTSOVITS_TOP_K", "5")
    monkeypatch.setenv("GPTSOVITS_TOP_P", "0.8")
    monkeypatch.setenv("GPTSOVITS_TEMPERATURE", "0.6")
    monkeypatch.setenv("GPTSOVITS_TEXT_LANG", "auto")
    rec = Recorder(ok_audio)
    make_adapter(rec).synthesize("Halo", ref, "x", tmp_path / "o.wav")
    body = json.loads(rec.requests[0].content)
    assert (body["top_k"], body["top_p"], body["temperature"], body["text_lang"]) == (5, 0.8, 0.6, "auto")


def test_indonesian_language_code_is_rejected_early(monkeypatch):
    monkeypatch.setenv("GPTSOVITS_TEXT_LANG", "id")
    with pytest.raises(ValueError, match="Indonesia"):
        GPTSoVITSAdapter()


def test_server_400_message_is_surfaced_and_no_file_left(tmp_path, ref):
    adapter = make_adapter(lambda r: httpx.Response(400, json={"message": "tts failed", "Exception": "CUDA out of memory"}))
    out = tmp_path / "o.wav"
    with pytest.raises(TTSEngineError, match="tts failed: CUDA out of memory"):
        adapter.synthesize("Halo", ref, "x", out)
    assert not out.exists() and not list(tmp_path.glob("*.part"))


def test_non_json_error_body(tmp_path, ref):
    adapter = make_adapter(lambda r: httpx.Response(500, text="Internal Server Error"))
    with pytest.raises(TTSEngineError, match="Internal Server Error"):
        adapter.synthesize("Halo", ref, "x", tmp_path / "o.wav")


def test_garbage_200_response_is_rejected_without_leaving_file(tmp_path, ref):
    adapter = make_adapter(lambda r: httpx.Response(200, content=b"<html>bukan audio</html>"))
    out = tmp_path / "o.wav"
    with pytest.raises(TTSEngineError, match="bukan audio WAV"):
        adapter.synthesize("Halo", ref, "x", out)
    assert not out.exists() and not list(tmp_path.glob("*.part"))


def test_existing_output_not_clobbered_by_failed_render(tmp_path, ref):
    out = tmp_path / "o.wav"
    out.write_bytes(b"lama")
    adapter = make_adapter(lambda r: httpx.Response(400, json={"message": "tts failed"}))
    with pytest.raises(TTSEngineError):
        adapter.synthesize("Halo", ref, "x", out)
    assert out.read_bytes() == b"lama"


def test_connect_error_has_actionable_message(tmp_path, ref):
    def boom(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(TTSEngineError, match="tidak terjangkau.*api_v2.py"):
        make_adapter(boom).synthesize("Halo", ref, "x", tmp_path / "o.wav")


def test_timeout_is_reported(tmp_path, ref):
    def slow(request):
        raise httpx.ReadTimeout("lambat", request=request)

    adapter = make_adapter(slow, timeout_s=7)
    with pytest.raises(TTSEngineError, match="batas waktu 7 detik"):
        adapter.synthesize("Halo", ref, "x", tmp_path / "o.wav")


def test_empty_text_rejected_before_any_request(tmp_path, ref):
    rec = Recorder(ok_audio)
    with pytest.raises(TTSEngineError, match="Teks kosong"):
        make_adapter(rec).synthesize("   ", ref, "x", tmp_path / "o.wav")
    assert rec.requests == []


# ---------- referensi 3-10 detik ----------
@pytest.mark.parametrize("seconds", [1.0, 12.0])
def test_reference_outside_3_to_10_seconds_rejected_locally(tmp_path, seconds):
    p = tmp_path / "r.wav"
    sf.write(str(p), np.zeros(int(24000 * seconds)), 24000)
    rec = Recorder(ok_audio)
    with pytest.raises(TTSEngineError, match="3-10 detik"):
        make_adapter(rec).synthesize("Halo", p, "x", tmp_path / "o.wav")
    assert rec.requests == []  # tidak membuang waktu GPU untuk request yang pasti gagal


def test_missing_reference_has_clear_error(tmp_path):
    with pytest.raises(TTSEngineError, match="tidak bisa dibaca"):
        make_adapter(ok_audio).synthesize("Halo", tmp_path / "tidak-ada.wav", "x", tmp_path / "o.wav")


# ---------- load_model / embedding ----------
def test_load_model_ok_when_server_answers_even_with_400():
    rec = Recorder(lambda r: httpx.Response(400, json={"message": "text is required"}))
    make_adapter(rec).load_model()  # 400 untuk /tts tanpa parameter = server hidup
    assert rec.requests[0].url.path == "/tts"


def test_load_model_fails_clearly_when_server_down():
    def boom(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(TTSEngineError, match="tidak terjangkau"):
        make_adapter(boom).load_model()


def test_load_model_sets_finetuned_weights_from_env(monkeypatch):
    monkeypatch.setenv("GPTSOVITS_GPT_WEIGHTS", "GPT_weights/saya.ckpt")
    monkeypatch.setenv("GPTSOVITS_SOVITS_WEIGHTS", "SoVITS_weights/saya.pth")
    rec = Recorder(lambda r: httpx.Response(200, json={"message": "success"}))
    make_adapter(rec).load_model()
    paths = [(r.url.path, r.url.params.get("weights_path")) for r in rec.requests]
    assert ("/set_gpt_weights", "GPT_weights/saya.ckpt") in paths
    assert ("/set_sovits_weights", "SoVITS_weights/saya.pth") in paths


def test_load_model_weight_failure_is_reported(monkeypatch):
    monkeypatch.setenv("GPTSOVITS_GPT_WEIGHTS", "x.ckpt")

    def respond(request):
        if request.url.path == "/set_gpt_weights":
            return httpx.Response(400, json={"message": "change gpt weight failed", "Exception": "no such file"})
        return httpx.Response(400, json={"message": "x"})

    with pytest.raises(TTSEngineError, match="change gpt weight failed: no such file"):
        make_adapter(respond).load_model()


def test_extract_embedding_validates_reference_and_writes_marker(tmp_path, ref):
    path = make_adapter(ok_audio).extract_speaker_embedding(ref, tmp_path / "e" / "voice.json")
    assert json.loads(path.read_text())["reference_duration_s"] == pytest.approx(5.0, abs=0.01)
    bad = tmp_path / "long.wav"
    sf.write(str(bad), np.zeros(24000 * 15), 24000)
    with pytest.raises(TTSEngineError, match="3-10 detik"):
        make_adapter(ok_audio).extract_speaker_embedding(bad, tmp_path / "e2.json")


# ---------- registry ----------
def test_registry_real_backend_returns_gpt_sovits(monkeypatch):
    monkeypatch.setenv("TTS_BACKEND", "real")
    monkeypatch.setattr(GPTSoVITSAdapter, "load_model", lambda self: None)  # tanpa server sungguhan
    registry.clear_cache()
    try:
        assert isinstance(registry.get_adapter("gpt_sovits"), GPTSoVITSAdapter)
    finally:
        registry.clear_cache()


def test_implausibly_short_audio_for_long_text_is_rejected(tmp_path, ref):
    """Regresi: server crash di Windows mengembalikan WAV senyap 1 detik dengan status 200."""
    out = tmp_path / "out.wav"
    long_text = "Ini kalimat yang cukup panjang untuk ukuran satu detik audio saja, jelas tidak mungkin."
    with pytest.raises(TTSEngineError, match="terlalu pendek"):
        make_adapter(ok_audio).synthesize(long_text, ref, "ref", out)
    assert not out.exists()


def test_silent_audio_is_rejected(tmp_path, ref):
    silent = io.BytesIO()
    sf.write(silent, np.zeros(32000), 32000, format="WAV", subtype="PCM_16")
    handler = lambda _: httpx.Response(200, content=silent.getvalue(), headers={"content-type": "audio/wav"})
    out = tmp_path / "out.wav"
    with pytest.raises(TTSEngineError, match="senyap"):
        make_adapter(handler).synthesize("Halo", ref, "ref", out)
    assert not out.exists()
