from pathlib import Path
from uuid import UUID

from fastapi import HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select

from . import (
    agent_skills,
    ai,
    api_keys,
    batches,
    catalog,
    demo,
    desk,
    feedback,
    generation,
    genledger,
    genrun,
    guest_media,
    inputs,
    markers,
    media,
    native_plugins,
    operations,
    planning,
    playback,
    production_files,
    project_index,
    releases,
    sharing,
    storage,
    streams,
    studio,
    tasks,
    transfers,
)
from .access import Database, actor, permissions, require
from .access import router as access_router
from .episodes import timeline
from .library import resolve_asset
from .mcp_http import create_app
from .models import Asset, Board, Episode, Project, Scene, Shot

app = create_app()
app.include_router(access_router)
app.include_router(generation.router)
app.include_router(genledger.router)
app.include_router(genrun.router)
app.include_router(api_keys.router)
app.include_router(ai.router)
app.include_router(ai.docs)
app.include_router(agent_skills.router)
app.include_router(native_plugins.router)
app.include_router(tasks.router)
app.include_router(batches.router)
app.include_router(inputs.router)
app.include_router(planning.router)
app.include_router(studio.router)
app.include_router(project_index.router)
app.include_router(production_files.router)
app.include_router(sharing.router)
app.include_router(guest_media.router)
app.include_router(demo.router)
app.include_router(desk.router)
app.include_router(releases.router)
app.include_router(markers.router)
app.include_router(media.router)
app.include_router(playback.router)
app.include_router(operations.router)
app.include_router(streams.router)
app.include_router(storage.router)
app.include_router(transfers.router)
app.include_router(catalog.router)
app.include_router(feedback.router)


@app.middleware("http")
async def local_writes(request: Request, call_next):
    # The deployment proxy terminates TLS for this exact configured host only.
    if app.state.https_host and request.headers.get("host", "").lower() == app.state.https_host:
        request.scope["scheme"] = "https"
    if request.method not in ("GET", "HEAD", "OPTIONS") and (
        request.headers.get("sec-fetch-site") in ("cross-site", "same-site")
        or (
            request.headers.get("origin")
            and request.headers["origin"] != f"{request.url.scheme}://{request.headers.get('host')}"
        )
    ):
        return JSONResponse({"detail": "不允许跨站写入"}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    return response


app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=4)


@app.get("/api/v1/boards")
def boards(db: Database):
    query = (
        select(Board.id, Project.title, Board.subtitle)
        .join(Project)
        .outerjoin(Episode, Episode.board_id == Board.id)
        .order_by(Episode.board_id.is_not(None), Board.id)
    )
    if not actor(db).admin:
        query = query.where(Project.id.in_(permissions(db, actor(db)).keys()))
    return db.execute(query).mappings().all()


@app.get("/api/v1/boards/{board_id}")
def board(board_id: str, db: Database):
    item = db.get(Board, board_id)
    if not item:
        raise HTTPException(404, "未找到审片版本")
    require(db, item.project_id)
    if ep := db.get(Episode, board_id):
        return timeline(db, item, ep)
    links = {
        source: {"draft": key, "draftCode": code}
        for key, code, source in db.execute(
            select(Shot.board_id, Shot.code, Shot.info["importedId"].as_string())
            .join(Episode, Shot.board_id == Episode.board_id)
            .where(Episode.project_id == item.project_id, ~Episode.archived, ~Shot.archived)
        )
    }
    scenes = db.scalars(select(Scene.info).where(Scene.board_id == board_id).order_by(Scene.position))
    shots = db.scalars(select(Shot).where(Shot.board_id == board_id).order_by(Shot.position))
    return {
        "id": item.id,
        "sourceProject": item.project_id,
        "title": item.settings.get("sourceTitle", db.get(Project, item.project_id).title),
        "subtitle": item.subtitle,
        **item.settings,
        "scenes": list(scenes),
        "rows": [dict(s.info, id=str(s.id), **links.get(str(s.id), {})) for s in shots],
    }


@app.get("/api/v1/assets/{asset_id}", response_class=FileResponse)
def asset(asset_id: UUID, db: Database):
    record = db.get(Asset, asset_id)
    if not record or record.retired:
        raise HTTPException(404, "未登记的素材")
    board = db.get(Board, record.board_id)
    require(db, board.project_id)
    if response := storage.redirect(record.path):
        return response
    root = Path(board.root)
    try:
        path = resolve_asset(root, record.path)
    except (OSError, RuntimeError):
        raise HTTPException(404, "源文件不可用") from None
    media_types = {".md": "text/plain", ".srt": "application/x-subrip", ".csv": "text/csv"}
    return FileResponse(
        path,
        media_type=media_types.get(path.suffix),
        filename=path.name,
        content_disposition_type="attachment" if path.suffix in {".csv", ".srt"} else "inline",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-cache"},
    )
