import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import colab_bootstrap as cb  # noqa: E402

NOTEBOOK = Path(__file__).resolve().parents[1] / "notebooks" / "voxcpm_server_colab.ipynb"


@pytest.mark.parametrize(
    "line,expected",
    [
        ("2026-12-18T10:00:00Z INF |  https://quiet-river-1234.trycloudflare.com  |", "https://quiet-river-1234.trycloudflare.com"),
        ("Visit https://a-b-c.trycloudflare.com now", "https://a-b-c.trycloudflare.com"),
        ("INF Requesting new quick Tunnel on trycloudflare.com...", None),
        ('ERR failed to request quick Tunnel: Post "https://api.trycloudflare.com/tunnel": EOF', None),  # bukan alamat tunnel
        ("tidak ada url", None),
    ],
)
def test_extract_tunnel_url(line, expected):
    assert cb.extract_tunnel_url(line) == expected


def test_laptop_config_has_all_three_variables_and_exact_values():
    text = cb.build_laptop_config("https://x-y.trycloudflare.com", "TOKEN123")
    assert "export TTS_BACKEND=real" in text
    assert "export VOXCPM_REMOTE_URL=https://x-y.trycloudflare.com" in text
    assert "export VOXCPM_REMOTE_TOKEN=TOKEN123" in text


def test_wait_for_health_succeeds_after_retries():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(200 if calls["n"] >= 3 else 503)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert cb.wait_for_health("http://x", lambda: True, timeout_s=5, interval_s=0.01, client=client) is True
    assert calls["n"] == 3


def test_wait_for_health_gives_up_when_process_died():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    assert cb.wait_for_health("http://x", lambda: False, timeout_s=5, interval_s=0.01, client=client) is False


def test_wait_for_health_times_out_and_survives_connection_errors():
    def handler(request):
        raise httpx.ConnectError("belum siap")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert cb.wait_for_health("http://x", lambda: True, timeout_s=0.1, interval_s=0.02, client=client) is False


def test_tail_missing_file_is_safe(tmp_path):
    assert "tidak tersedia" in cb.tail(tmp_path / "tidak-ada.log")


def test_tail_returns_last_lines(tmp_path):
    p = tmp_path / "a.log"
    p.write_text("\n".join(f"baris {i}" for i in range(100)), encoding="utf-8")
    out = cb.tail(p, lines=3)
    assert out.splitlines() == ["baris 97", "baris 98", "baris 99"]


# ---------- notebook ----------
def load_nb():
    return json.loads(NOTEBOOK.read_text(encoding="utf-8"))


def test_notebook_is_valid_json_with_code_and_markdown():
    nb = load_nb()
    assert nb["nbformat"] == 4
    kinds = {c["cell_type"] for c in nb["cells"]}
    assert kinds == {"markdown", "code"}
    for c in nb["cells"]:
        if c["cell_type"] == "code":
            assert c["outputs"] == [] and c["execution_count"] is None  # tanpa output tersimpan (bisa memuat token)


def test_notebook_calls_existing_scripts_and_no_secrets():
    text = "".join("".join(c["source"]) for c in load_nb()["cells"])
    assert "colab_bootstrap.py" in text
    assert "github.com/JepriAlber/framedenstudio" in text
    assert (Path(__file__).resolve().parents[1] / "scripts" / "colab_bootstrap.py").exists()
    for needle in ("VOXCPM_REMOTE_TOKEN=", "hf_", "ghp_", "gho_"):
        assert needle not in text


def test_notebook_does_not_reinstall_torch():
    text = "".join("".join(c["source"]) for c in load_nb()["cells"] if c["cell_type"] == "code")
    assert "pip install" in text and "torch" not in text.split("pip install", 1)[1].splitlines()[0]
