"""
Menyalakan server VoxCPM + tunnel HTTPS di Google Colab / Kaggle / mesin GPU sewaan, lalu mencetak
pengaturan yang harus disalin ke laptop. Dipanggil oleh notebooks/voxcpm_server_colab.ipynb.

Langkah: buat token acak -> jalankan voxcpm_server.py (host 127.0.0.1) -> buka tunnel cloudflared ->
tunggu model termuat -> cetak URL + token -> tetap berjalan sampai dihentikan (Ctrl+C / Interrupt).

Keamanan: alamat tunnel bersifat publik; satu-satunya pelindung adalah token acak. Token dikirim ke server
lewat environment (bukan argumen baris perintah) dan hanya dicetak sekali di layar Anda. Jangan membagikan
output notebook ini.
"""
import argparse
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import List, Optional

import httpx

ROOT = Path(__file__).resolve().parents[1]
# "api.trycloudflare.com" adalah endpoint pendaftaran cloudflared (muncul di pesan error), BUKAN alamat tunnel.
TUNNEL_URL_RE = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")
CLOUDFLARED_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"


def extract_tunnel_url(line: str) -> Optional[str]:
    """Ambil URL trycloudflare.com dari satu baris log cloudflared."""
    m = TUNNEL_URL_RE.search(line)
    return m.group(0) if m else None


def build_laptop_config(url: str, token: str) -> str:
    return (
        "# --- Salin ke terminal laptop SEBELUM menjalankan scripts/dev.sh (Git Bash) ---\n"
        "export TTS_BACKEND=real\n"
        f"export VOXCPM_REMOTE_URL={url}\n"
        f"export VOXCPM_REMOTE_TOKEN={token}\n"
        "# Lalu: bash scripts/dev.sh  -> buat suara di Voice Vault dengan engine VoxCPM2"
    )


def tail(path: Path, lines: int = 25) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return "(log tidak tersedia)"


def wait_for_health(url: str, alive, timeout_s: float, interval_s: float = 3.0, client: Optional[httpx.Client] = None) -> bool:
    """Tunggu GET {url}/health = 200. `alive()` False -> menyerah lebih awal."""
    own = client is None
    client = client or httpx.Client(timeout=10.0)
    deadline = time.monotonic() + timeout_s
    try:
        while time.monotonic() < deadline:
            if not alive():
                return False
            try:
                if client.get(f"{url}/health").status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(interval_s)
        return False
    finally:
        if own:
            client.close()


def ensure_cloudflared(dest: Path) -> Path:
    found = shutil.which("cloudflared")
    if found:
        return Path(found)
    print("Mengunduh cloudflared (rilis resmi Cloudflare)...", flush=True)
    urllib.request.urlretrieve(CLOUDFLARED_URL, dest)
    dest.chmod(0o755)
    return dest


def start_tunnel(binary: Path, port: int, log_path: Path, timeout_s: float = 60.0):
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(binary), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
        stdout=log, stderr=subprocess.STDOUT, text=True,
    )
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"cloudflared berhenti.\n{tail(log_path)}")
        url = extract_tunnel_url(log_path.read_text(encoding="utf-8", errors="replace"))
        if url:
            return proc, url
        time.sleep(1)
    proc.terminate()
    raise SystemExit(f"URL tunnel tidak muncul dalam {timeout_s:g} detik.\n{tail(log_path)}")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=9890)
    ap.add_argument("--health-timeout", type=float, default=900.0, help="detik menunggu model termuat (unduh bobot bisa lama)")
    ap.add_argument("--workdir", type=Path, default=Path("/tmp") if os.name != "nt" else Path.cwd())
    ap.add_argument("--no-tunnel", action="store_true", help="tanpa tunnel (uji lokal)")
    ap.add_argument("--server-script", type=Path, default=ROOT / "voxcpm_server.py", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    args.workdir.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    server_log = args.workdir / "voxcpm_server.log"
    env = {**os.environ, "VOXCPM_SERVER_TOKEN": token, "VOXCPM_SERVER_HOST": "127.0.0.1", "VOXCPM_SERVER_PORT": str(args.port)}

    print("1/3 Menyalakan server VoxCPM (memuat model; pertama kali bisa beberapa menit)...", flush=True)
    server = subprocess.Popen(
        [sys.executable, "-u", str(args.server_script)], cwd=str(ROOT), env=env,
        stdout=open(server_log, "w", encoding="utf-8"), stderr=subprocess.STDOUT, text=True,
    )
    tunnel = None
    try:
        url = f"http://127.0.0.1:{args.port}"
        if not args.no_tunnel:
            print("2/3 Membuka tunnel HTTPS...", flush=True)
            tunnel, url = start_tunnel(ensure_cloudflared(args.workdir / "cloudflared"), args.port, args.workdir / "cloudflared.log")
        print("3/3 Menunggu server siap...", flush=True)
        if not wait_for_health(f"http://127.0.0.1:{args.port}", lambda: server.poll() is None, args.health_timeout):
            print(f"\nServer GAGAL siap. Log terakhir:\n{tail(server_log)}", flush=True)
            return 1
        if tunnel is not None and not wait_for_health(url, lambda: tunnel.poll() is None, 90.0):
            print(f"\nTunnel tidak meneruskan ke server. Log cloudflared:\n{tail(args.workdir / 'cloudflared.log')}", flush=True)
            return 1

        print("\nSERVER SIAP. Biarkan sel ini tetap berjalan; menghentikannya mematikan server.\n", flush=True)
        print(build_laptop_config(url, token), flush=True)
        print("\nAlamat tunnel berubah setiap sesi. Jangan bagikan output ini (berisi token).", flush=True)
        while True:
            time.sleep(5)
            if server.poll() is not None:
                print(f"\nServer berhenti. Log terakhir:\n{tail(server_log)}", flush=True)
                return 1
            if tunnel is not None and tunnel.poll() is not None:
                print("\nTunnel terputus. Jalankan ulang sel ini untuk mendapatkan alamat baru.", flush=True)
                return 1
    except KeyboardInterrupt:
        print("\nDihentikan.", flush=True)
        return 0
    finally:
        for p in (tunnel, server):
            if p is not None and p.poll() is None:
                p.terminate()


if __name__ == "__main__":
    sys.exit(main())
