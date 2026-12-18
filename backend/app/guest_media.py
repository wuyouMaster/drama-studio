"""Recipient-only media. No redirect, signed storage URL or internal object ID leaves this boundary."""

import re
from hashlib import file_digest, sha256
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from PIL import Image, ImageOps
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from . import media, origins, storage, tasks
from .access import MAKE, Raw, activity
from .episodes import media_dir
from .library import resolve_asset
from .models import Asset, Board, Episode, MediaVersion, Notice, Resource, Shot
from .operations import cloud
from .release_files import original
from .share_access import guest, missing, selected
from .sharing import ITEM
from .streams import playlist

router = APIRouter(prefix="/api/v1")


def playback(db, request, uid, item):
    row = selected(guest(db, uid, request), item, "client")
    v = db.get(MediaVersion, UUID(row["version_id"]))
    if not v or v.slot != "video" or str(v.shot_id) != row["shot_id"]:
        raise missing()
    return row, v


def rendition(db, row, v, level=None):
    if level is None:
        ref = UUID(row["cover"])
        if v.preview_id != ref:
            raise missing()
    else:
        if not 0 <= level < len(row["levels"]):
            raise missing()
        entry = row["levels"][level]
        if entry not in v.renditions:
            raise missing()
        ref = UUID(entry["asset"])
    asset = db.get(Asset, ref)
    if not asset or asset.retired or ref == v.asset_id or asset.board_id != db.get(Shot, v.shot_id).board_id:
        raise missing()
    return asset


@router.get(ITEM + "/master.m3u8")
def master(uid: UUID, item: UUID, request: Request, db: Raw):
    row, _ = playback(db, request, uid, item)
    lines = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS"]
    for i, r in enumerate(row["levels"]):
        lines.extend(
            [
                f"#EXT-X-STREAM-INF:BANDWIDTH={r['bandwidth']},AVERAGE-BANDWIDTH={r['average']},RESOLUTION={r['width']}x{r['height']}",
                f"level-{i}.m3u8",
            ]
        )
    return playlist("\n".join(lines) + "\n")


@router.get(ITEM + "/level-{level}.m3u8")
def variant(uid: UUID, item: UUID, level: int, request: Request, db: Raw):
    row, v = playback(db, request, uid, item)
    asset = rendition(db, row, v, level)
    content = (asset.playlist or "").replace(f"/api/v1/assets/{asset.id}", f"level-{level}.mp4")
    if not content or "/" in content or str(asset.id) in content:
        raise missing()
    return playlist(content)


def byte_range(header, size):
    match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", header)
    if match and any(match.groups()):
        first, last = match.groups()
        start = int(first) if first else max(0, size - int(last))
        end = min(size - 1, int(last)) if first and last else size - 1
        if start <= end:
            return start, end
    raise HTTPException(416, "无效的读取范围", headers={"Content-Range": f"bytes */{size}"})


def serve(db, request, asset, content_type):
    headers = {"X-Content-Type-Options": "nosniff", "Accept-Ranges": "bytes"}
    if not asset.path.startswith("oss://"):
        try:
            path = resolve_asset(Path(db.get(Board, asset.board_id).root).resolve(), asset.path)
        except (OSError, RuntimeError):
            raise missing() from None
        db.rollback()
        return FileResponse(path, media_type=content_type, headers=headers)
    cfg, key = cloud(asset.path)
    size = asset.byte_size
    if not size:
        raise missing()
    db.rollback()
    start, end = 0, size - 1
    partial = request.headers.get("range")
    if partial:
        start, end = byte_range(partial, size)
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers["Content-Length"] = str(end - start + 1)
    source = storage.ObjectReader(cfg, key, size, keep=True)

    def parts():
        with source:
            source.seek(start)
            while source.tell() <= end:
                yield source.read(min(512 * 1024, end - source.tell() + 1))

    return StreamingResponse(parts(), status_code=206 if partial else 200, headers=headers, media_type=content_type)


@router.get(ITEM + "/poster")
def poster(uid: UUID, item: UUID, request: Request, db: Raw):
    row, v = playback(db, request, uid, item)
    return serve(db, request, rendition(db, row, v), "image/jpeg")


@router.get(ITEM + "/level-{level}.mp4")
def segment(uid: UUID, item: UUID, level: int, request: Request, db: Raw):
    row, v = playback(db, request, uid, item)
    return serve(db, request, rendition(db, row, v, level), "video/mp4")


@router.get(ITEM + "/preview.mp4")
def preview(uid: UUID, item: UUID, request: Request, db: Raw):
    row, v = playback(db, request, uid, item)
    level = max(range(len(row["levels"])), key=lambda i: row["levels"][i]["height"])
    return serve(db, request, rendition(db, row, v, level), "video/mp4")


@router.get(ITEM + "/refs/{ref}")
def reference(uid: UUID, item: UUID, ref: UUID, request: Request, db: Raw, download: bool = False):
    share = guest(db, uid, request)
    row = selected(share, item, "vendor")
    if download and not share.download:
        raise HTTPException(403, "未开放参考图下载")
    entry = next((r for r in row["refs"] if r["id"] == str(ref)), None)
    if not entry:
        raise missing()
    resource = db.get(Resource, UUID(entry["resource_id"]))
    if not resource or resource.archived or resource.project_id != share.project_id:
        raise missing()
    photo = next((p for p in resource.photos if p["id"] == entry["photo_id"]), None)
    if not photo or photo.get("checksum") != entry["checksum"]:
        raise missing()
    root = (
        Path(db.get(Board, photo["board"]).root) if photo.get("board") else media_dir() / "resources" / str(resource.id)
    )
    image = SimpleNamespace(path=photo["path"], retired=False, byte_size=photo.get("size"))
    headers = {"X-Content-Type-Options": "nosniff"}
    try:
        with original(image, root) as stream:
            data = stream.read(32 * 1024**2 + 1)
        if len(data) > 32 * 1024**2 or sha256(data).hexdigest() != entry["checksum"]:
            raise missing()
        if download:
            ext = Path(photo["path"]).suffix.lower()
            headers["Content-Disposition"] = f'attachment; filename="reference{ext if ext in media.IMAGES else ""}"'
            return Response(data, media_type="application/octet-stream", headers=headers)
        with Image.open(BytesIO(data)) as picture:
            picture.thumbnail((960, 540))
            output = BytesIO()
            ImageOps.exif_transpose(picture).convert("RGB").save(output, "JPEG", quality=82)
            return Response(output.getvalue(), media_type="image/jpeg", headers=headers)
    except (OSError, RuntimeError, ValueError):
        raise missing() from None


def preflight(db, uid, item, request):
    share = guest(db, uid, request)
    selected(share, item, "vendor")
    key = share.project_id
    db.rollback()
    return key


def submit(db, key, uid, item, request, video, note, request_id):
    checksum = file_digest(video.file, "sha256").hexdigest()
    video.file.seek(0)
    fingerprint = origins.digest([checksum, video.filename, note])
    tasks.lock_plan(db, key)
    # Match the account, episode, shot, task, share lock order used by
    # account removal and archiving. Re-authorize after waiting on other writers.
    row = selected(guest(db, uid, request), item, "vendor")
    owner = tasks.assignee(db, key, UUID(row["owner"]), MAKE)
    shot = db.get(Shot, UUID(row["shot_id"]))
    ep = db.get(Episode, shot.board_id, with_for_update=True, populate_existing=True)
    shot = db.get(Shot, shot.id, with_for_update=True, populate_existing=True)
    task = tasks.get_task(db, key, UUID(row["task"]), lock=True)
    share = guest(db, uid, request, write=True)
    row = selected(share, item, "vendor")
    if row.get("request") == request_id and row.get("fingerprint") == fingerprint:
        return {"number": row["delivered"]}
    if row["delivered"] or any(r.get("request") == request_id for r in share.items):
        raise HTTPException(409, "请勿重复交片")
    if (
        ep.archived
        or ep.project_id != key
        or shot.archived
        or shot.board_id != ep.board_id
        or task.shot_id != shot.id
        or task.board_id != ep.board_id
        or task.revision != row["revision"]
        or task.owner_id != owner.id
        or task.status not in ("待开始", "进行中")
    ):
        raise missing()
    tasks.ensure_ready(db, task)
    # The coordinator remains accountable for the upload (including self-review
    # restrictions). The distinct display identity and share ID travel with it.
    db.info["actor"] = SimpleNamespace(
        id=owner.id, name="外包 · " + share.recipient, username="guest-" + str(uid)[:8], admin=False
    )
    ep.revision += 1
    shot.revision += 1
    with storage.media_transaction(db) as cleanup:
        version = media.add_version(
            db, ep, shot, "video", video, note or "外包交片", cleanup, task.version_id, prepared=row["inputs"]
        )
        version.origin = {**version.origin, "source": "外包", "share_id": str(uid)}
        if not task.version_id:
            if task.status == "待开始":
                task.status = "进行中"
                task.revision += 1
                tasks.record(db, task, "开始制作", batch=True)
            task.revision += 1
            task.status = "待验收"
            task.delivery_id = version.id
            tasks.record(db, task, "提交验收", version.note, delivery=version)
        number = version.number
        share.items = [
            {
                **r,
                "delivered": number,
                "version_id": str(version.id),
                "revision": task.revision,
                "request": request_id,
                "fingerprint": fingerprint,
            }
            if r["id"] == str(item)
            else r
            for r in share.items
        ]
        activity(db, key, "外包交片", uid, task=str(task.id), version=str(version.id), recipient=share.recipient)
        db.add(
            Notice(
                account_id=owner.id,
                project_id=key,
                body=f"外包交片 · {shot.code} V{number}",
                url=f"/?project={key}&view=tasks&task={task.id}",
            )
        )
    return {"number": number}


@router.post(ITEM + "/deliver", status_code=201)
async def deliver(uid: UUID, item: UUID, request: Request, db: Raw):
    # Gate before reading a multipart body, then recheck under lock after the upload.
    key = await run_in_threadpool(preflight, db, uid, item, request)
    size = request.headers.get("content-length", "")
    if not re.fullmatch(r"[0-9]{1,12}", size) or not 0 < int(size) <= 1025 * 1024**2:
        raise HTTPException(413, "请选择非空文件，最大 1024 MB")
    async with request.form(max_files=1, max_fields=2, max_part_size=8192) as form:
        video = form.get("video")
        note = form.get("note", "")
        try:
            request_id = str(UUID(str(form.get("request_id"))))
        except ValueError:
            raise HTTPException(422, "无效的提交编号") from None
        if not isinstance(video, UploadFile) or not isinstance(note, str) or len(note) > 500:
            raise HTTPException(422, "请检查视频或交片说明")
        return await run_in_threadpool(submit, db, key, uid, item, request, video, note.strip(), request_id)
