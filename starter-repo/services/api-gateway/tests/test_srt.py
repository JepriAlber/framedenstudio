from app.core.srt import build_srt, format_timestamp


def test_format_timestamp():
    assert format_timestamp(0) == "00:00:00,000"
    assert format_timestamp(1250) == "00:00:01,250"
    assert format_timestamp(3_723_456) == "01:02:03,456"
    assert format_timestamp(360_000_000) == "100:00:00,000"
    assert format_timestamp(-5) == "00:00:00,000"


def test_build_srt_numbering_and_blank_lines():
    srt = build_srt(
        [
            {"start_ms": 0, "end_ms": 1500, "text": "Halo dunia."},
            {"start_ms": 1850, "end_ms": 3000, "text": "Apa kabar?"},
        ]
    )
    assert srt == (
        "1\n00:00:00,000 --> 00:00:01,500\nHalo dunia.\n"
        "\n"
        "2\n00:00:01,850 --> 00:00:03,000\nApa kabar?\n"
    )


def test_end_before_start_is_fixed():
    srt = build_srt([{"start_ms": 2000, "end_ms": 1000, "text": "x"}])
    assert "00:00:02,000 --> 00:00:02,000" in srt


def test_multiline_text_is_collapsed_and_unicode_kept():
    srt = build_srt([{"start_ms": 0, "end_ms": 10, "text": "baris satu\n\nbaris dua   café ☕"}])
    assert "baris satu baris dua café ☕" in srt
    assert "\n\n" not in srt.rstrip("\n").split("-->")[1].split("\n", 1)[1]  # tidak ada baris kosong di dalam entri


def test_empty_entries():
    assert build_srt([]) == ""
