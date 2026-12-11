#!/usr/bin/env bash
# Jalankan Redis + API + worker TTS (mock) untuk pengembangan lokal. Ctrl+C menghentikan semuanya.
# Pakai: bash scripts/dev.sh   -> buka http://localhost:8000
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REDIS_BIN="${REDIS_BIN:-/c/laragon/bin/redis/redis-x64-5.0.14.1/redis-server.exe}"
PORT_REDIS="${PORT_REDIS:-6390}"
PORT_API="${PORT_API:-8000}"
export STORAGE_DIR="${STORAGE_DIR:-$ROOT/services/api-gateway/storage}"
export REDIS_URL="redis://localhost:$PORT_REDIS/0"
export TTS_BACKEND="${TTS_BACKEND:-mock}"
mkdir -p "$STORAGE_DIR"
PIDS=()
trap 'kill "${PIDS[@]}" 2>/dev/null' EXIT INT TERM
"$REDIS_BIN" --port "$PORT_REDIS" --save "" --appendonly no >/dev/null 2>&1 & PIDS+=($!)
sleep 1
(cd "$ROOT/workers/tts-engine" && "$ROOT/services/api-gateway/venv/Scripts/python" worker.py) & PIDS+=($!)
cd "$ROOT/services/api-gateway"
echo "Studio: http://localhost:$PORT_API  (TTS_BACKEND=$TTS_BACKEND)"
./venv/Scripts/python -m uvicorn app.main:app --port "$PORT_API"
