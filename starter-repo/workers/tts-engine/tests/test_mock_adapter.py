import hashlib
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from adapters.base_tts import BaseTTSAdapter
from adapters.mock_tts import MockTTSAdapter
from adapters import registry

REF = Path("ignored.wav")


def synth(tmp_path, text, speed=1.0, name="out.wav"):
    out = tmp_path / name
    return MockTTSAdapter().synthesize(text, REF, "ref", out, speed=speed)


def test_is_base_adapter():
    assert isinstance(MockTTSAdapter(), BaseTTSAdapter)
    MockTTSAdapter().load_model()  # no-op, tidak error


def test_writes_valid_mono_24k_wav(tmp_path):
    out = synth(tmp_path / "sub" / "dir", "halo dunia ini tes")  # folder induk dibuat otomatis
    info = sf.info(str(out))
    assert out.exists() and info.format == "WAV"
    assert info.samplerate == 24000 and info.channels == 1
    data, _ = sf.read(str(out))
    assert np.max(np.abs(data)) > 0.1  # bukan hening


def test_duration_grows_with_text_and_shrinks_with_speed(tmp_path):
    short = sf.info(str(synth(tmp_path, "satu dua", name="a.wav"))).duration
    long_ = sf.info(str(synth(tmp_path, "satu dua tiga empat lima enam tujuh delapan", name="b.wav"))).duration
    fast = sf.info(str(synth(tmp_path, "satu dua tiga empat lima enam tujuh delapan", speed=1.5, name="c.wav"))).duration
    assert long_ > short
    assert fast < long_
    assert long_ == pytest.approx(8 * 0.35, abs=0.01)


def test_minimum_duration(tmp_path):
    assert sf.info(str(synth(tmp_path, "ya"))).duration == pytest.approx(0.4, abs=0.01)


def test_deterministic_output(tmp_path):
    a = synth(tmp_path, "teks yang sama persis", name="a.wav")
    b = synth(tmp_path, "teks yang sama persis", name="b.wav")
    assert hashlib.sha256(a.read_bytes()).hexdigest() == hashlib.sha256(b.read_bytes()).hexdigest()


def test_different_text_different_audio(tmp_path):
    a = synth(tmp_path, "teks pertama di sini", name="a.wav")
    b = synth(tmp_path, "teks kedua di sana", name="b.wav")
    assert a.read_bytes() != b.read_bytes()


def test_embedding_is_deterministic_npy(tmp_path):
    adapter = MockTTSAdapter()
    p1 = adapter.extract_speaker_embedding(REF, tmp_path / "e1.npy")
    p2 = adapter.extract_speaker_embedding(REF, tmp_path / "e2.npy")
    assert p1.exists() and p1.suffix == ".npy"
    assert np.array_equal(np.load(p1), np.load(p2))


# ---------- registry ----------
def test_registry_caches_one_adapter_per_engine(monkeypatch):
    monkeypatch.delenv("TTS_BACKEND", raising=False)
    registry.clear_cache()
    a = registry.get_adapter("gpt_sovits")
    assert a is registry.get_adapter("gpt_sovits")
    assert isinstance(a, MockTTSAdapter)
    assert registry.get_adapter("openvoice") is not a  # engine lain, instance lain
    registry.clear_cache()


def test_registry_real_backend_unknown_engine_not_implemented(monkeypatch):
    monkeypatch.setenv("TTS_BACKEND", "real")
    registry.clear_cache()
    with pytest.raises(NotImplementedError, match="openvoice"):
        registry.get_adapter("openvoice")


def test_registry_unknown_backend(monkeypatch):
    monkeypatch.setenv("TTS_BACKEND", "ngawur")
    registry.clear_cache()
    with pytest.raises(ValueError):
        registry.get_adapter("gpt_sovits")
