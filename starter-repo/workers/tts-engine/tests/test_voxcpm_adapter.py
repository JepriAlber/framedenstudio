"""Tes adapter VoxCPM tanpa model asli: modul `voxcpm` diganti tiruan yang meniru API README-nya."""
import sys
import types

import numpy as np
import pytest
import soundfile as sf

from adapters import registry
from adapters.mock_tts import MockTTSAdapter
from adapters.voxcpm import TTSEngineError, VoxCPMAdapter

MODEL_SR = 48000


class FakeModel:
    def __init__(self, fail=None, output=None):
        self.calls = []
        self.fail = fail
        self.output = output
        self.tts_model = types.SimpleNamespace(sample_rate=MODEL_SR)

    def generate(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise self.fail
        if self.output is not None:
            return self.output
        t = np.arange(MODEL_SR * 2) / MODEL_SR  # 2 detik
        return (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


@pytest.fixture
def fake_voxcpm(monkeypatch):
    holder = types.SimpleNamespace(model=FakeModel(), loaded=[])

    class FakeVoxCPM:
        @staticmethod
        def from_pretrained(model_id, **kw):
            holder.loaded.append((model_id, kw))
            return holder.model

    monkeypatch.setitem(sys.modules, "voxcpm", types.SimpleNamespace(VoxCPM=FakeVoxCPM))
    return holder


@pytest.fixture
def ref(tmp_path):
    path = tmp_path / "ref.wav"
    sf.write(str(path), 0.2 * np.sin(2 * np.pi * 180 * np.arange(24000 * 5) / 24000), 24000)
    return path


def make(**kw):
    a = VoxCPMAdapter()
    a.load_model()
    return a


def test_load_model_uses_env_model_and_skips_denoiser(fake_voxcpm, monkeypatch):
    monkeypatch.setenv("VOXCPM_MODEL", "/models/voxcpm2")
    VoxCPMAdapter().load_model()
    assert fake_voxcpm.loaded == [("/models/voxcpm2", {"load_denoiser": False})]


def test_load_model_is_idempotent(fake_voxcpm):
    a = VoxCPMAdapter()
    a.load_model()
    a.load_model()
    assert len(fake_voxcpm.loaded) == 1


def test_missing_package_gives_actionable_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "voxcpm", None)  # None => ImportError saat diimpor
    with pytest.raises(TTSEngineError, match="requirements-voxcpm.txt"):
        VoxCPMAdapter().load_model()


def test_model_load_failure_is_wrapped(monkeypatch):
    class Boom:
        @staticmethod
        def from_pretrained(*a, **k):
            raise OSError("tidak ada koneksi")

    monkeypatch.setitem(sys.modules, "voxcpm", types.SimpleNamespace(VoxCPM=Boom))
    with pytest.raises(TTSEngineError, match="Gagal memuat model"):
        VoxCPMAdapter().load_model()


def test_synthesize_uses_ultimate_cloning_arguments(fake_voxcpm, ref, tmp_path):
    out = tmp_path / "o" / "x.wav"
    VoxCPMAdapter().synthesize("Halo dunia.", ref, "  transkrip persis  ", out, seed=777)
    call = fake_voxcpm.model.calls[0]
    assert call["text"] == "Halo dunia."
    assert call["prompt_text"] == "transkrip persis"
    # klip yang sama untuk prompt dan reference (saran README untuk kemiripan terbaik)
    assert call["prompt_wav_path"] == call["reference_wav_path"] == str(ref.resolve())
    assert call["seed"] == 777 and call["cfg_value"] == 2.0 and call["inference_timesteps"] == 10


def test_seed_omitted_when_none(fake_voxcpm, ref, tmp_path):
    VoxCPMAdapter().synthesize("Halo.", ref, "t", tmp_path / "x.wav")
    assert "seed" not in fake_voxcpm.model.calls[0]


def test_env_overrides_cfg_and_timesteps(fake_voxcpm, ref, tmp_path, monkeypatch):
    monkeypatch.setenv("VOXCPM_CFG_VALUE", "1.5")
    monkeypatch.setenv("VOXCPM_TIMESTEPS", "6")
    VoxCPMAdapter().synthesize("Halo.", ref, "t", tmp_path / "x.wav")
    assert fake_voxcpm.model.calls[0]["cfg_value"] == 1.5
    assert fake_voxcpm.model.calls[0]["inference_timesteps"] == 6


def test_bad_env_number_is_clear_error(monkeypatch):
    monkeypatch.setenv("VOXCPM_CFG_VALUE", "banyak")
    with pytest.raises(TTSEngineError, match="VOXCPM_CFG_VALUE"):
        VoxCPMAdapter()


def test_output_written_at_model_sample_rate_without_leftovers(fake_voxcpm, ref, tmp_path):
    out = tmp_path / "x.wav"
    result = VoxCPMAdapter().synthesize("Halo.", ref, "t", out)
    info = sf.info(str(result))
    assert result == out and info.samplerate == MODEL_SR and info.channels == 1
    assert info.duration == pytest.approx(2.0, abs=0.01)
    assert not list(tmp_path.glob("*.part"))


def test_speed_changes_duration_not_sample_rate(fake_voxcpm, ref, tmp_path):
    pytest.importorskip("pedalboard")
    base = tmp_path / "a.wav"
    fast = tmp_path / "b.wav"
    slow = tmp_path / "c.wav"
    a = VoxCPMAdapter()
    a.synthesize("Halo.", ref, "t", base, speed=1.0)
    a.synthesize("Halo.", ref, "t", fast, speed=1.5)
    a.synthesize("Halo.", ref, "t", slow, speed=0.75)
    d0, df, ds = (sf.info(str(p)).duration for p in (base, fast, slow))
    assert df == pytest.approx(d0 / 1.5, rel=0.08)
    assert ds == pytest.approx(d0 / 0.75, rel=0.08)
    assert sf.info(str(fast)).samplerate == MODEL_SR


def test_speed_close_to_one_skips_stretch(fake_voxcpm, ref, tmp_path, monkeypatch):
    monkeypatch.setattr(VoxCPMAdapter, "_stretch", staticmethod(lambda *a: pytest.fail("tidak boleh stretch")))
    VoxCPMAdapter().synthesize("Halo.", ref, "t", tmp_path / "x.wav", speed=1.005)


def test_cuda_oom_becomes_engine_error(fake_voxcpm, ref, tmp_path):
    fake_voxcpm.model.fail = RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
    with pytest.raises(TTSEngineError, match="out of memory"):
        VoxCPMAdapter().synthesize("Halo.", ref, "t", tmp_path / "x.wav")
    assert not (tmp_path / "x.wav").exists()


@pytest.mark.parametrize("bad", [np.array([], dtype=np.float32), np.array([0.1, np.nan, 0.2], dtype=np.float32)])
def test_empty_or_nan_output_rejected(fake_voxcpm, ref, tmp_path, bad):
    fake_voxcpm.model.output = bad
    with pytest.raises(TTSEngineError, match="kosong atau rusak"):
        VoxCPMAdapter().synthesize("Halo.", ref, "t", tmp_path / "x.wav")
    assert not (tmp_path / "x.wav").exists()


def test_two_dimensional_output_is_flattened(fake_voxcpm, ref, tmp_path):
    fake_voxcpm.model.output = np.full((1, MODEL_SR), 0.1, dtype=np.float32)
    out = VoxCPMAdapter().synthesize("Halo.", ref, "t", tmp_path / "x.wav")
    assert sf.info(str(out)).channels == 1


def test_input_validation(fake_voxcpm, ref, tmp_path):
    a = VoxCPMAdapter()
    with pytest.raises(TTSEngineError, match="Teks kosong"):
        a.synthesize("   ", ref, "t", tmp_path / "x.wav")
    with pytest.raises(TTSEngineError, match="Transkrip referensi"):
        a.synthesize("Halo.", ref, "  ", tmp_path / "x.wav")
    with pytest.raises(TTSEngineError, match="tidak ditemukan"):
        a.synthesize("Halo.", tmp_path / "hilang.wav", "t", tmp_path / "x.wav")
    assert fake_voxcpm.model.calls == []  # validasi gagal sebelum model dipanggil


@pytest.mark.parametrize("seconds,msg", [(1.0, "terlalu pendek"), (31.0, "terlalu panjang")])
def test_reference_duration_limits(fake_voxcpm, tmp_path, seconds, msg):
    path = tmp_path / "r.wav"
    sf.write(str(path), np.zeros(int(16000 * seconds), dtype=np.float32), 16000)
    with pytest.raises(TTSEngineError, match=msg):
        VoxCPMAdapter().synthesize("Halo.", path, "t", tmp_path / "x.wav")


def test_non_wav_reference_rejected(fake_voxcpm, tmp_path):
    path = tmp_path / "r.wav"
    path.write_bytes(b"bukan audio")
    with pytest.raises(TTSEngineError, match="bukan WAV"):
        VoxCPMAdapter().synthesize("Halo.", path, "t", tmp_path / "x.wav")


def test_extract_speaker_embedding_writes_marker(ref, tmp_path):
    marker = VoxCPMAdapter().extract_speaker_embedding(ref, tmp_path / "e" / "emb.json")
    assert '"voxcpm"' in marker.read_text(encoding="utf-8")


# ---------- registry ----------
def test_registry_builds_voxcpm_for_real_backend(fake_voxcpm, monkeypatch):
    registry.clear_cache()
    monkeypatch.setenv("TTS_BACKEND", "real")
    try:
        assert isinstance(registry.get_adapter("voxcpm"), VoxCPMAdapter)
    finally:
        registry.clear_cache()


def test_registry_mock_backend_ignores_engine(monkeypatch):
    registry.clear_cache()
    monkeypatch.setenv("TTS_BACKEND", "mock")
    try:
        assert isinstance(registry.get_adapter("voxcpm"), MockTTSAdapter)
    finally:
        registry.clear_cache()


def test_registry_unknown_real_engine_lists_supported(monkeypatch):
    registry.clear_cache()
    monkeypatch.setenv("TTS_BACKEND", "real")
    with pytest.raises(NotImplementedError, match="gpt_sovits, voxcpm"):
        registry.get_adapter("openvoice")
    registry.clear_cache()
