import math
import os
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import pytest
import soundfile as sf
from scipy.signal import resample_poly

from app.core.audio_dsp import AudioMasteringPipeline

SR_IN = 24000


def write_sine(path: Path, seconds: float, freq=440.0, amp=0.5, sr=SR_IN, channels=1, subtype="PCM_16"):
    t = np.arange(int(seconds * sr)) / sr
    x = amp * np.sin(2 * np.pi * freq * t)
    if channels > 1:
        x = np.stack([x] * channels, axis=1)
    sf.write(str(path), x, sr, subtype=subtype)
    return path


def items_for(paths, pauses, texts=None):
    return [
        {"audio_path": str(p), "raw_text": (texts[i] if texts else f"Kalimat {i + 1}."), "pause_after_ms": pauses[i]}
        for i, p in enumerate(paths)
    ]


def measure(path: Path):
    data, sr = sf.read(str(path), dtype="float64")
    lufs = pyln.Meter(sr).integrated_loudness(data)
    up = resample_poly(data, 4, 1)
    tp = 20 * math.log10(np.max(np.abs(up)))
    return lufs, tp, len(data) / sr


def parse_srt(text):
    out = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        m = re.match(r"(\d+):(\d+):(\d+),(\d+) --> (\d+):(\d+):(\d+),(\d+)", lines[1])
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, m.groups())
        out.append((((h1 * 60 + m1) * 60 + s1) * 1000 + ms1, ((h2 * 60 + m2) * 60 + s2) * 1000 + ms2, lines[2]))
    return out


@pytest.fixture
def pipe():
    return AudioMasteringPipeline()


# ---------- QA-05: loudness & peak ----------
def test_ten_blocks_varied_amplitude_hit_target_loudness(tmp_path, pipe):
    amps = [0.05, 0.9, 0.2, 0.6, 0.1, 0.8, 0.3, 0.45, 0.7, 0.15]
    paths = [write_sine(tmp_path / f"b{i}.wav", 1.5 + (i % 3) * 0.5, freq=200 + 60 * i, amp=a) for i, a in enumerate(amps)]
    out_wav, out_srt = tmp_path / "m.wav", tmp_path / "m.srt"
    pipe.assemble_and_master(items_for(paths, [350] * 9 + [0]), out_wav, out_srt)

    lufs, tp, _ = measure(out_wav)
    assert -14.5 <= lufs <= -13.5, f"LUFS {lufs:.2f}"
    assert tp <= -1.0 + 1e-6, f"true peak {tp:.2f} dBTP"
    assert sf.info(str(out_wav)).subtype == "PCM_24"


def test_report_matches_independent_measurement(tmp_path, pipe):
    paths = [write_sine(tmp_path / f"b{i}.wav", 2.0, amp=0.4) for i in range(3)]
    pipe.assemble_and_master(items_for(paths, [300, 300, 0]), tmp_path / "m.wav", tmp_path / "m.srt")
    lufs, tp, dur = measure(tmp_path / "m.wav")
    rep = pipe.last_report
    assert rep["lufs"] == pytest.approx(lufs, abs=0.1)
    assert rep["true_peak_db"] == pytest.approx(tp, abs=0.2)
    assert rep["total_duration_ms"] == pytest.approx(dur * 1000, abs=2)


def test_loud_peaky_input_never_exceeds_true_peak(tmp_path, pipe):
    # impuls kuat: normalisasi LUFS akan mendorong peak > 0 dBFS bila limiter/guard salah
    x = np.zeros(SR_IN * 2)
    x[::2400] = 1.0
    x += 0.2 * np.sin(2 * np.pi * 300 * np.arange(len(x)) / SR_IN)
    p = tmp_path / "peaky.wav"
    sf.write(str(p), np.clip(x, -1, 1), SR_IN)
    pipe.assemble_and_master(items_for([p], [0]), tmp_path / "m.wav", tmp_path / "m.srt")
    _, tp, _ = measure(tmp_path / "m.wav")
    assert tp <= -1.0 + 1e-6


# ---------- QA-06: timeline & SRT ----------
@pytest.mark.parametrize("crossfade_ms", [15, 0])
def test_srt_timestamps_match_real_positions(tmp_path, pipe, crossfade_ms):
    durs = [1.2, 0.8, 2.0, 1.5]
    pauses = [350, 650, 350, 0]
    paths = [write_sine(tmp_path / f"b{i}.wav", d, freq=250 + 100 * i) for i, d in enumerate(durs)]
    texts = ["Satu.", "Dua?", "Tiga!", "Empat."]
    _, srt_path, total_ms = pipe.assemble_and_master(
        items_for(paths, pauses, texts), tmp_path / "m.wav", tmp_path / "m.srt", crossfade_ms=crossfade_ms
    )

    expected, cursor = [], 0
    for d, p in zip(durs, pauses):
        expected.append((cursor, cursor + round(d * 1000)))
        cursor += round(d * 1000) + p
    assert total_ms == pytest.approx(cursor, abs=2)  # total = jumlah durasi + jeda

    entries = parse_srt(srt_path.read_text(encoding="utf-8"))
    assert [e[2] for e in entries] == texts  # raw_text, bukan teks ternormalisasi
    for (start, end, _), (exp_start, exp_end) in zip(entries, expected):
        assert abs(start - exp_start) < 50 and abs(end - exp_end) < 50

    # file master benar-benar sepanjang total
    _, _, wav_dur = measure(tmp_path / "m.wav")
    assert wav_dur * 1000 == pytest.approx(total_ms, abs=2)


def test_pauses_are_digital_silence_and_segments_have_audio(tmp_path, pipe):
    paths = [write_sine(tmp_path / f"b{i}.wav", 1.0, amp=0.5) for i in range(2)]
    pipe.assemble_and_master(items_for(paths, [1000, 0]), tmp_path / "m.wav", tmp_path / "m.srt")
    data, sr = sf.read(str(tmp_path / "m.wav"))
    gap = data[int(1.1 * sr): int(1.9 * sr)]  # di dalam jeda 1000 ms (1.0-2.0 s), jauh dari tepi fade
    assert np.max(np.abs(gap)) < 1e-4
    assert np.max(np.abs(data[int(0.2 * sr): int(0.8 * sr)])) > 0.05


def test_fade_removes_clicks_at_block_edges(tmp_path):
    paths = [write_sine(tmp_path / f"b{i}.wav", 1.0, amp=0.9) for i in range(2)]
    outs = {}
    for fade in (0, 15):
        p = AudioMasteringPipeline()
        p.assemble_and_master(items_for(paths, [0, 0]), tmp_path / f"m{fade}.wav", tmp_path / f"m{fade}.srt", crossfade_ms=fade)
        data, sr = sf.read(str(tmp_path / f"m{fade}.wav"))
        edge = int(1.0 * sr)  # sambungan blok 1 -> 2
        outs[fade] = np.max(np.abs(np.diff(data[edge - 5: edge + 5])))
    assert outs[15] < outs[0]  # lompatan sampel di sambungan lebih kecil bila ada fade


# ---------- input beragam ----------
def test_mixed_sample_rates_channels_and_bit_depths(tmp_path, pipe):
    a = write_sine(tmp_path / "a.wav", 1.0, sr=24000, channels=1, subtype="PCM_16")
    b = write_sine(tmp_path / "b.wav", 1.0, sr=44100, channels=2, subtype="PCM_24")
    c = write_sine(tmp_path / "c.wav", 1.0, sr=32000, channels=1, subtype="FLOAT")
    _, _, total_ms = pipe.assemble_and_master(items_for([a, b, c], [200, 200, 0]), tmp_path / "m.wav", tmp_path / "m.srt")
    info = sf.info(str(tmp_path / "m.wav"))
    assert info.samplerate == 44100 and info.channels == 1
    assert total_ms == pytest.approx(3 * 1000 + 400, abs=3)


def test_mp3_export_is_320kbps_and_same_length(tmp_path, pipe):
    paths = [write_sine(tmp_path / f"b{i}.wav", 3.0, amp=0.4) for i in range(2)]
    _, _, total_ms = pipe.assemble_and_master(
        items_for(paths, [300, 0]), tmp_path / "m.wav", tmp_path / "m.srt", mp3_path=tmp_path / "m.mp3"
    )
    info = sf.info(str(tmp_path / "m.mp3"))
    assert info.format == "MP3"
    kbps = os.path.getsize(tmp_path / "m.mp3") * 8 / info.duration / 1000
    assert 300 <= kbps <= 335, f"{kbps:.0f} kbps"
    assert info.duration * 1000 == pytest.approx(total_ms, abs=80)


def test_very_short_audio_does_not_crash(tmp_path, pipe):
    p = write_sine(tmp_path / "pendek.wav", 0.2, amp=0.5)  # < 0.4 s: terlalu pendek untuk meter LUFS
    pipe.assemble_and_master(items_for([p], [0]), tmp_path / "m.wav", tmp_path / "m.srt")
    assert (tmp_path / "m.wav").exists()
    assert pipe.last_report["lufs"] is None


# ---------- error handling ----------
def test_empty_items_raises(tmp_path, pipe):
    with pytest.raises(ValueError, match="Tidak ada blok audio."):
        pipe.assemble_and_master([], tmp_path / "m.wav", tmp_path / "m.srt")


def test_silent_audio_raises(tmp_path, pipe):
    p = tmp_path / "hening.wav"
    sf.write(str(p), np.zeros(SR_IN * 2), SR_IN)
    with pytest.raises(ValueError, match="hening"):
        pipe.assemble_and_master(items_for([p], [0]), tmp_path / "m.wav", tmp_path / "m.srt")


def test_error_leaves_no_temp_or_partial_files(tmp_path, pipe):
    good = write_sine(tmp_path / "ok.wav", 1.0)
    items = items_for([good, tmp_path / "tidak-ada.wav"], [100, 0])
    out_dir = tmp_path / "out"
    with pytest.raises(Exception):
        pipe.assemble_and_master(items, out_dir / "m.wav", out_dir / "m.srt", mp3_path=out_dir / "m.mp3")
    assert not out_dir.exists() or list(out_dir.iterdir()) == []
    assert not list(tmp_path.glob("*.raw.wav"))


def test_encode_failure_cleans_already_written_outputs(tmp_path, pipe, monkeypatch):
    good = write_sine(tmp_path / "ok.wav", 1.0)
    out_dir = tmp_path / "out"
    real_write = sf.write

    def flaky_write(path, *a, **k):
        if str(path).endswith(".mp3"):
            raise RuntimeError("encoder gagal")
        return real_write(path, *a, **k)

    monkeypatch.setattr("app.core.audio_dsp.sf.write", flaky_write)
    with pytest.raises(RuntimeError):
        pipe.assemble_and_master(items_for([good], [0]), out_dir / "m.wav", out_dir / "m.srt", mp3_path=out_dir / "m.mp3")
    assert list(out_dir.iterdir()) == []  # wav yang sudah tertulis ikut dibersihkan


# ---------- verifikasi independen dengan ffmpeg (opsional) ----------
def _ffmpeg():
    return os.getenv("FFMPEG_BINARY") or shutil.which("ffmpeg")


@pytest.mark.skipif(_ffmpeg() is None, reason="ffmpeg tidak ada di PATH (set FFMPEG_BINARY untuk mengaktifkan)")
def test_ffmpeg_ebur128_agrees(tmp_path, pipe):
    amps = [0.05, 0.9, 0.2, 0.6, 0.1, 0.8, 0.3, 0.45, 0.7, 0.15]
    paths = [write_sine(tmp_path / f"b{i}.wav", 2.0, freq=200 + 60 * i, amp=a) for i, a in enumerate(amps)]
    pipe.assemble_and_master(items_for(paths, [350] * 9 + [0]), tmp_path / "m.wav", tmp_path / "m.srt")
    res = subprocess.run(
        [_ffmpeg(), "-nostats", "-i", str(tmp_path / "m.wav"), "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    summary = res.stderr.split("Summary:")[-1]
    integrated = float(re.search(r"I:\s+(-?\d+\.\d+) LUFS", summary).group(1))
    true_peak = float(re.search(r"Peak:\s+(-?\d+\.\d+) dBFS", summary).group(1))
    assert -14.5 <= integrated <= -13.5
    assert true_peak <= -1.0 + 0.05


# ---------- materi mirip ucapan (crest factor tinggi): limiter benar-benar bekerja ----------
def speech_like(path: Path, seconds=6.0, sr=SR_IN, seed=0, spike=0.0):
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    t = np.arange(n) / sr
    carrier = sum(np.sin(2 * np.pi * f * t + rng.uniform(0, 6)) for f in (120, 240, 480, 960, 1900, 3100)) / 6
    env = np.clip(np.sin(2 * np.pi * 3.5 * t) ** 2 + 0.15 * rng.standard_normal(n), 0, None)  # suku kata ~3.5 Hz
    x = carrier * env
    if spike:
        x[sr // 3:: sr // 2] += spike  # puncak tajam periodik (plosif)
    x = 0.8 * x / np.max(np.abs(x))
    sf.write(str(path), x, sr, subtype="PCM_16")
    return path


@pytest.mark.parametrize("spike", [0.0, 0.7])
def test_speech_like_material_reaches_target_with_limiting(tmp_path, pipe, spike):
    paths = [speech_like(tmp_path / f"s{i}.wav", seed=i, spike=spike) for i in range(4)]
    pipe.assemble_and_master(items_for(paths, [350, 350, 650, 0]), tmp_path / "m.wav", tmp_path / "m.srt")
    lufs, tp, _ = measure(tmp_path / "m.wav")
    assert -14.5 <= lufs <= -13.5, f"LUFS {lufs:.2f} (TP {tp:.2f})"
    assert tp <= -1.0 + 1e-6, f"true peak {tp:.2f}"


def test_limiter_is_transparent_below_ceiling_and_never_boosts():
    from app.core.audio_dsp import limit_true_peak, true_peak_db

    sr = 44100
    x = (0.1 * np.sin(2 * np.pi * 440 * np.arange(sr) / sr)).astype(np.float32)
    assert limit_true_peak(x, sr, -1.0) is x  # di bawah langit-langit: tidak disentuh sama sekali
    loud = (1.5 * np.sin(2 * np.pi * 440 * np.arange(sr) / sr)).astype(np.float32)
    out = limit_true_peak(loud, sr, -1.0)
    assert true_peak_db(out, sr) <= -1.0 + 0.1
    assert np.all(np.abs(out) <= np.abs(loud) + 1e-7)  # hanya mengurangi gain
