from contextlib import ExitStack
from hashlib import file_digest
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

import av
from fastapi import APIRouter, Form, HTTPException, UploadFile
from PIL import Image, ImageOps
from pydantic import Field, ValidationError
from sqlalchemy import func, select

from . import storage
from .access import actor
from .models import Asset, Board, MediaVersion, ReviewEvent
from .studio import Database, FormData, ShotData, apply_shot, finish, lock_episode, require_shot
from .tasks import submitted

router = APIRouter(prefix="/api/v1/episodes/{key}")
VERSIONS = "/shots/{uid}/versions"
Slot = Literal["S", "E", "audio", "video"]
IMAGES = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
MOVIES = {".mp4": "mov", ".webm": "matroska"}
SOUNDS = {".mp3": "mp3", ".wav": "wav", ".m4a": "mov", ".ogg": "ogg"}


def validate_file(file, slot, suffix):
    try:
        if slot in ("S", "E"):
            with Image.open(file, formats=[IMAGES[suffix]]) as img:
                if img.width * img.height > 40_000_000:
                    raise HTTPException(413, "图片超过 4000 万像素")
                img.thumbnail((960, 540))
                return ImageOps.exif_transpose(img).convert("RGB")
        fmt = (MOVIES if slot == "video" else SOUNDS)[suffix]
        with av.open(file, mode="r", format=fmt, options={"protocol_whitelist": "pipe"}) as container:
            streams = container.streams.video if slot == "video" else container.streams.audio
            if not streams or next(container.decode(streams[0]), None) is None:
                raise ValueError
    except (KeyError, OSError, ValueError, IndexError, Image.DecompressionBombError, SyntaxError, EOFError):
        raise HTTPException(422, "素材无法解码，请检查文件内容和格式") from None
    finally:
        file.seek(0)


@router.post(VERSIONS, status_code=201)
def upload(
    key: str,
    uid: UUID,
    revision: int,
    slot: Slot,
    db: Database,
    file: UploadFile | None = None,
    staged: str = Form(""),
    note: Annotated[str, Form(max_length=500)] = "",
    replaces: UUID | None = None,
):
    file = storage.shots(db, key, staged, {slot: file})[slot]
    if not file:
        raise HTTPException(422, "缺少上传文件")
    ep = lock_episode(db, key, revision)
    shot = require_shot(db, key, uid)
    with ExitStack() as cleanup:
        item = add_version(db, ep, shot, slot, file, note, cleanup, replaces)
        result = finish(db, key, version=item.id, number=item.number)
        cleanup.pop_all()
        return result


class UploadData(FormData):
    uid: UUID | None = None
    shot: ShotData | None = None
    note: str = Field("", max_length=500)


@router.post("/uploads", status_code=201)
def upload_shot(
    key: str,
    revision: int,
    db: Database,
    metadata: str = Form(...),
    staged: str = Form(""),
    S: UploadFile | None = None,
    E: UploadFile | None = None,
    video: UploadFile | None = None,
    audio: UploadFile | None = None,
):
    """Commit one shot and its files together, including any review events."""
    try:
        data = UploadData.model_validate_json(metadata)
    except ValidationError:
        raise HTTPException(422, "请检查镜号、场次、时长和说明") from None
    S, E, video, audio = storage.shots(db, key, staged, {"S": S, "E": E, "video": video, "audio": audio}).values()
    if (data.uid is None) == (data.shot is None) or not any((S, E, video, audio)):
        raise HTTPException(422, "请选择已有镜头或填写新镜头，并上传至少一个文件")
    ep = lock_episode(db, key, revision)
    shot = require_shot(db, key, data.uid) if data.uid else apply_shot(db, key, data.shot)
    if (
        video
        and data.uid
        and db.scalar(
            select(MediaVersion.id)
            .where(
                MediaVersion.shot_id == shot.id,
                MediaVersion.slot == "video",
                MediaVersion.review.in_(["待返工", "返工中"]),
            )
            .limit(1)
        )
    ):
        raise HTTPException(409, "本镜有返工任务，请从回片审核页重交视频")
    db.flush()
    with ExitStack() as cleanup:
        for slot, file in (("S", S), ("E", E), ("audio", audio), ("video", video)):
            if file:
                add_version(db, ep, shot, slot, file, data.note, cleanup)
        result = finish(db, shot.id, code=shot.code, revision=ep.revision)
        cleanup.pop_all()
        return result


def add_version(
    db, ep, shot, slot: Slot, file: UploadFile, note: str, cleanup: ExitStack, replaces: UUID | None = None
):
    key, uid = ep.board_id, shot.id
    name = Path(file.filename or "file").name[:240]
    suffix = Path(name).suffix.lower()
    formats = MOVIES if slot == "video" else SOUNDS if slot == "audio" else IMAGES
    if suffix not in formats:
        raise HTTPException(422, "格式不支持，可上传 " + "、".join(formats))
    limit = 1024 if slot == "video" else 64 if slot == "audio" else 32
    if not file.size or file.size > limit * 1024**2:
        raise HTTPException(413, f"请选择非空文件，最大 {limit} MB")
    preview = validate_file(file.file, slot, suffix)
    if shot.archived:
        raise HTTPException(409, "请先恢复镜头")
    if replaces and not note.strip():
        raise HTTPException(422, "重交时请说明修改内容")
    if replaces:
        old = db.get(MediaVersion, replaces)
        if (
            slot != "video"
            or not old
            or old.slot != "video"
            or old.shot_id != uid
            or old.review not in ("待返工", "返工中")
        ):
            raise HTTPException(409, "只能对本镜待返工或返工中的视频重交")
        old.review = "已重交"
    folder = Path(db.get(Board, key).root)
    cfg = storage.for_project(db, ep.project_id)
    number = (
        db.scalar(select(func.max(MediaVersion.number)).where(MediaVersion.shot_id == uid, MediaVersion.slot == slot))
        or 0
    ) + 1

    def store(ext, source):
        ref = uuid4()
        checksum = None
        if not isinstance(source, storage.ObjectReader):
            source.seek(0)
            checksum = file_digest(source, "sha256").hexdigest()
        size = source.size if isinstance(source, storage.ObjectReader) else source.seek(0, 2)
        path = storage.persist(cfg, folder / (str(ref) + ext), source, cleanup)
        db.add(Asset(id=ref, board_id=key, path=path, checksum=checksum, byte_size=size))
        return ref

    asset = store(suffix, file.file)
    thumbnail = store(".jpg", storage.jpeg(preview)) if preview else None
    db.flush()
    ref = uuid4()
    item = MediaVersion(
        uploader_id=actor(db).id,
        id=ref,
        shot_id=uid,
        asset_id=asset,
        processing="排队中" if slot == "video" else None,
        preview_id=thumbnail,
        slot=slot,
        number=number,
        name=name,
        note=note.strip(),
        active=number == 1 and slot != "video",
        review=("待复审" if replaces else "待审核") if slot == "video" else None,
        replaces=replaces,
    )
    db.add(item)
    if slot == "video":
        db.flush()
        submitted(db, ep.project_id, shot, item)
    if replaces:
        db.add(
            ReviewEvent(
                version_id=replaces,
                action="重交新版",
                message=f"V{number} · {note.strip()}",
                category="综合",
                reviewer=actor(db).name,
                owner="",
                priority="普通",
            )
        )
    return item


@router.put(VERSIONS + "/{version}")
def adopt(key: str, uid: UUID, version: UUID, revision: int, active: bool, db: Database):
    lock_episode(db, key, revision)
    shot = require_shot(db, key, uid)
    target = db.get(MediaVersion, version)
    if not target or target.shot_id != uid or shot.archived:
        raise HTTPException(404, "镜头或素材版本不可用")
    if active and target.slot == "video" and target.review != "已通过":
        raise HTTPException(409, "请先审核通过该版视频")
    if active:
        current = db.scalar(
            select(MediaVersion).where(
                MediaVersion.shot_id == uid, MediaVersion.slot == target.slot, MediaVersion.active
            )
        )
        if current:
            current.active = False
            db.flush()
    target.active = active
    return finish(db, key)
