#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$HOME/.local/bin:$PATH"
API_PORT="${API_PORT:-8100}"
WEB_PORT="${WEB_PORT:-5186}"
export API_ORIGIN="http://127.0.0.1:$API_PORT"
WEB_URL="http://127.0.0.1:$WEB_PORT"
open_review() {
    echo "审片台 $WEB_URL/"
    if [[ "${OPEN_BROWSER:-0}" == 1 ]]; then open "$WEB_URL/"; fi
}
if curl -fsS --max-time 2 "$WEB_URL/api/v1/session" 2>/dev/null | grep -q '^{'; then
    open_review
    exit 0
fi

cd "$ROOT/frontend"
if [[ ! -x node_modules/.bin/vite || ! -f node_modules/@noble/hashes/legacy.js || ! -f node_modules/hls.js/dist/hls.light.mjs ]]; then npm ci --no-fund --no-audit; fi
cd "$ROOT/backend"
uv sync --frozen
.venv/bin/python -m app.bootstrap

api_pid=""
web_pid=""
cleanup() {
    if [[ -n "$web_pid" ]]; then kill "$web_pid" 2>/dev/null || true; fi
    if [[ -n "$api_pid" ]]; then kill "$api_pid" 2>/dev/null || true; fi
    wait || true
}
trap cleanup EXIT
trap 'exit 0' INT TERM
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" --no-access-log &
api_pid=$!
cd "$ROOT/frontend"
node_modules/.bin/vite --port "$WEB_PORT" &
web_pid=$!
for i in {1..60}; do
    kill -0 "$api_pid" "$web_pid"
    if curl -fsS --max-time 2 "$WEB_URL/api/v1/session" 2>/dev/null | grep -q '^{'; then
        open_review
        while kill -0 "$api_pid" "$web_pid" 2>/dev/null; do sleep 2; done
        exit 1
    fi
    sleep 0.5
done
echo "服务启动超时，请查看上面的错误信息。" >&2
exit 1
