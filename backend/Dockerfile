FROM ghcr.io/astral-sh/uv:0.13.9 AS uv
FROM python:3.12-slim-bookworm AS dependencies
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /opt/studio
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache --no-managed-python

FROM python:3.12-slim-bookworm
WORKDIR /opt/studio
ENV PATH="/opt/studio/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    MEDIA_DIR=/data/media STUDIO_STORAGE_CONFIG=/data/config/storage.json \
    STUDIO_MCP_ROOT=/data/exchange V10_ROOT=/imports/v10 STUDIO_V10_CONFIG=/data/config/v10.json
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --gid 10001 studio && useradd --uid 10001 --gid studio --create-home studio \
    && mkdir -p /data/media /data/config /data/exchange /imports/v10 \
    && mkdir -p /share-access && chown -R studio:studio /data /share-access
COPY --from=dependencies /opt/studio/.venv ./.venv
COPY alembic.ini LICENSE ./
COPY migrations/ migrations/
COPY app/ app/
COPY --chmod=755 docker-entrypoint.sh /usr/local/bin/studio-start
USER studio
RUN python -c "from app.agent_skills import manifest; from app.native_plugins import CLIENTS, package; assert len(manifest()['skills']) == 9; [package(c, 'http://127.0.0.1:8080') for c in CLIENTS]"
RUN python -c "import av, psycopg, subprocess, imageio_ffmpeg as ff; subprocess.run([ff.get_ffmpeg_exe(), '-v', 'error', '-f', 'lavfi', '-i', 'color=s=64x64:d=0.1', '-c:v', 'libx264', '-f', 'null', '-'], check=True)"
EXPOSE 8100
CMD ["studio-start"]
