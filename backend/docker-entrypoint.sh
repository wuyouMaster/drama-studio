#!/bin/sh
set -eu
umask 077
if [ -z "${DATABASE_URL:-}" ]; then
    : "${POSTGRES_HOST:?Provide DATABASE_URL or POSTGRES_HOST}"
    : "${POSTGRES_PASSWORD:?Set the PostgreSQL password}"
fi
: "${STUDIO_SETUP_TOKEN:?Set a private initial setup token}"
if [ "${#STUDIO_SETUP_TOKEN}" -lt 32 ]; then
    echo "STUDIO_SETUP_TOKEN must be at least 32 characters" >&2
    exit 1
fi
mkdir -p "$MEDIA_DIR" "$STUDIO_MCP_ROOT" "$(dirname "$STUDIO_STORAGE_CONFIG")"
python -m app.bootstrap
exec uvicorn app.main:app --host 0.0.0.0 --port 8100 --no-access-log --no-proxy-headers
