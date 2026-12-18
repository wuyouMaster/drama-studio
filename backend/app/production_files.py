"""Project attachments live alongside, never in place of, selected takes."""

import json
import unicodedata
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select

from . import storage
from .access import Database, activity, actor
from .catalog import project_for
from .episodes import media_dir
from .library import resolve_asset
from .media import IMAGES, MOVIES, SOUNDS, validate_file
from .models import Episode, ProductionFile, Shot

router = APIRouter(prefix="/api/v1/projects/{key}/materials")
TEXT = {".md", ".txt", ".csv", ".tsv", ".srt", ".vtt", ".ass", ".json"}
MB = 1024**2


def folder(uid):
    return media_dir() / ".production" / str(uid)


def inspect_file(item):
    name = unicodedata.normalize("NFC", item.filename or "").strip()
    if not name or len(name) > 180 or "/" in name or "\\" in name or any(ord(c) < 32 for c in name):
        raise HTTPException(422, "请使用有效的文件名")
    suffix = Path(name).suffix.lower()
    if suffix in IMAGES:
        kind, slot, limit = "image", "S", 32
    elif suffix in SOUNDS:
        kind, slot, limit = "audio", "audio", 64
    elif suffix in MOVIES:
        kind, slot, limit = "video", "video", 1024
    elif suffix in TEXT:
        kind, slot, limit = "workflow" if suffix == ".json" else "document", None, 16
    else:
        raise HTTPException(422, "不支持此制作文件格式")
    if not item.size or item.size > limit * MB:
        raise HTTPException(413, "文件为空或超过该类型大小上限")
    if slot:
        validate_file(item.file, slot, suffix)
    else:
        try:
            text = item.file.read().decode("utf-8-sig")
            if "\x00" in text:
                raise ValueError
            if suffix == ".json":
                json.loads(text)
        except (ValueError, RecursionError):
            raise HTTPException(422, "请检查文档编码或 JSON 格式") from None
    item.file.seek(0)
    checksum = file_digest(item.file, "sha256").hexdigest()
    item.file.seek(0)
    return name, suffix, kind, checksum


@router.post("")
def upload(
    key: str,
    db: Database,
    files: list[UploadFile],
    label: Annotated[str, Form(max_length=64)] = "制作文件",
    board: Annotated[str | None, Form()] = None,
    shot: Annotated[UUID | None, Form()] = None,
    json_document: Annotated[bool, Form()] = False,
):
    project_for(db, key)
    if not 1 <= len(files) <= 50 or sum(f.size or 0 for f in files) > 1024 * MB:
        raise HTTPException(413, "每批最多 50 份制作文件，合计不超过 1 GiB")
    label = label.strip() or "制作文件"
    # Lock the project before duplicate lookup so concurrent retries converge.
    project_for(db, key, writing=True)
    if board is not None:
        episode = db.get(Episode, board, with_for_update=True)
        if not episode or episode.project_id != key or episode.archived:
            raise HTTPException(404, "未找到可用分集")
    if shot is not None:
        row = db.get(Shot, shot, with_for_update=True)
        if not row or row.board_id != board or row.archived:
            raise HTTPException(404, "未找到可用镜头")
    cfg = storage.for_project(db, key)
    receipts = []
    with storage.media_transaction(db) as cleanup:
        for item in files:
            name, suffix, kind, checksum = inspect_file(item)
            if json_document and kind == "workflow":
                kind = "document"
            identity = json.dumps([board, str(shot), label, name, checksum, kind])
            fingerprint = sha256(identity.encode()).hexdigest()
            existing = db.scalar(
                select(ProductionFile).where(
                    ProductionFile.project_id == key, ProductionFile.fingerprint == fingerprint
                )
            )
            if existing:
                receipts.append({"id": existing.id, "checksum": checksum, "created": False})
                continue
            uid = uuid4()
            path = storage.persist(cfg, folder(uid) / (uid.hex + suffix), item.file, cleanup)
            db.add(
                ProductionFile(
                    id=uid,
                    project_id=key,
                    board_id=board,
                    shot_id=shot,
                    name=name,
                    kind=kind,
                    label=label,
                    path=path,
                    byte_size=item.size,
                    checksum=checksum,
                    fingerprint=fingerprint,
                    uploader_id=actor(db).id,
                )
            )
            receipts.append({"id": uid, "checksum": checksum, "created": True})
        created = [str(r["id"]) for r in receipts if r["created"]]
        if created:
            activity(db, key, "上传制作文件", shot or board or key, files=created)
    return {"files": receipts, "created": len(created)}


@router.get("/{uid}/file", response_class=FileResponse)
def download(key: str, uid: UUID, db: Database):
    project_for(db, key)
    item = db.get(ProductionFile, uid)
    if not item or item.project_id != key:
        raise HTTPException(404, "未找到制作文件")
    if redirect := storage.redirect(item.path):
        return redirect
    try:
        path = resolve_asset(folder(uid), item.path)
    except (OSError, RuntimeError):
        raise HTTPException(404, "源文件不可用") from None
    return FileResponse(
        path,
        filename=item.name,
        media_type=storage.TYPES.get(path.suffix, "application/octet-stream"),
        content_disposition_type="attachment" if item.kind in {"document", "workflow"} else "inline",
        headers={"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"},
    )
