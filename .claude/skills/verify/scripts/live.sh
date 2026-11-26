#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
pkill -f "[u]vicorn wabot.main:app" || true
sleep 2
set -a
source .env
set +a
export WABOT_HMAC_KEY="${WABOT_HMAC_KEY:-live-test-key}"
nohup .venv/bin/python -m uvicorn wabot.main:app --host 127.0.0.1 --port 8000 > "${LIVE_LOG:-/tmp/wabot-live.log}" 2>&1 &
echo "wabot live pid $!"
