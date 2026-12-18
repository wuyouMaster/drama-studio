"""Durable, single-submit queue and task-scoped executor receipts."""

import logging
import os
import re
import secrets
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import file_digest, sha256
from pathlib import Path
from threading import Event, Thread
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from . import generator, genledger, origins
from .access import CHECK, MAKE, MANAGE, Raw, digest
from .db import engine
from .episodes import media_dir
from .inputs import photo_stream
from .media import validate_file
from .models import Account, Episode, Member, Project, Resource, Shot
from .models import Generation as Job

router = APIRouter(prefix="/api/v1/execution")
log = logging.getLogger(__name__)
MAX_FILE = 128 * 1024**2
ORDER = r"^[A-Za-z0-9_.:-]{1,128}$"
PRE = {"待复核", "待报价", "待审批"}


def now():
    return datetime.now(UTC)


def path(uid, name="take.mp4"):
    return media_dir() / ".generation" / str(uid) / name


def lock(db, value):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:value, 0))"), {"value": str(value)})


def transition(j, state, by, action, reason=""):
    j.history = [{"at": now().isoformat(), "by": by, "action": action, "reason": reason}, *(j.history or [])]
    j.state = state
    j.detail = reason
    j.revision = (j.revision or 0) + 1
    j.wake = None
    j.lease = None


def spec(j):
    return {
        **{k: j.config[k] for k in ("prompt", "dialogue", "seconds", "seed", "parent_external_id")},
        "id": str(j.id),
        "shot_code": j.config["code"],
        "stage": j.stage,
        "unit": j.unit,
        "quote": j.quote,
        "fingerprint": j.fingerprint,
        "parent_id": str(j.parent_id) if j.parent_id else None,
    }


def available(j, cfg):
    return cfg["enabled"] and j.provider == cfg["identity"]


def authorized(db, j):
    for user, roles in [(j.approver_id, MANAGE), (j.creator_id, CHECK if j.config["selection"] else MAKE)]:
        account = db.get(Account, user)
        if not account or not account.enabled or account.temporary:
            return False
        if not account.admin:
            entry = db.get(Member, (j.project_id, user))
            if not entry or entry.role not in roles:
                return False
    return True


def assign_order(db, j, order):
    if j.external_id and j.external_id != order:
        raise HTTPException(409, "外部任务号与原单不一致")
    if not j.external_id:
        lock(db, (j.provider, order))
        if db.scalar(select(Job.id).where(Job.provider == j.provider, Job.external_id == order)):
            raise HTTPException(409, "外部任务号与原单不一致")
        j.external_id = order


def pending(db, j, reason):
    genledger.pending(db, j.project_id, j.id, reason)
    transition(j, "待核账", "系统", "核对原单", reason)


def settled(j):
    if j.receipt.get("status") == "succeeded":
        transition(j, "取回中", "系统", "核账完成")
        j.wake = now()
    else:
        transition(j, "失败", "系统", "生成失败")
        j.token_hash = None


def receive(db, j, data):
    """Ignore late events, never replace a terminal receipt, even after manual reconciliation."""
    assign_order(db, j, data["external_id"])
    prior = j.receipt or {}
    seq = prior.get("seq", 0)
    resume = j.state == "待核账" and data == prior and data["status"] == "running"
    if data["seq"] < seq or (data == prior and not resume):
        return
    if (
        (data["seq"] == seq and not resume)
        or prior.get("status") in ("succeeded", "failed")
        or j.state not in {"提交中", "生成中", "待核账"}
    ):
        raise HTTPException(409, "回执与原单不一致")
    if j.upload and (
        data.get("sha256", j.upload["checksum"]) != j.upload["checksum"]
        or data["status"] == "succeeded"
        and j.upload["offset"] != j.upload["size"]
    ):
        raise HTTPException(409, "请核对上传进度和文件摘要")
    j.receipt = data
    if data["status"] == "running":
        genledger.acknowledge(db, j.project_id, j.id, j.external_id)
        transition(j, "生成中", "执行器", "已接单")
        if generator.describe()["lookup"]:
            j.wake = now() + timedelta(seconds=5)
        elif j.token_hash:
            j.wake = j.expires
        else:
            pending(db, j, "无法确认执行结果，请核对原单")
        return
    j.actual = data["actual"]
    if genledger.settle(db, j.project_id, j.id, j.actual, j.external_id):
        settled(j)
    else:
        transition(j, "待核账", "执行器", "费用与报价不符")


class Receipt(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    external_id: str = Field(pattern=ORDER)
    request_id: str | None = None
    unit: genledger.Unit | None = None
    seq: int = Field(ge=1, le=2147483647)
    status: Literal["running", "succeeded", "failed"]
    actual: int | None = Field(default=None, ge=0, le=10**12)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


def scoped(db, uid, request):
    header = request.headers.get("authorization", "")
    secret = header[7:] if header[:7].lower() == "bearer " else ""
    j = db.scalar(
        select(Job).where(Job.id == uid, Job.token_hash == digest(secret), Job.expires > now()).with_for_update()
    )
    if not secret or not j or db.get(Project, j.project_id).archived or not authorized(db, j):
        raise HTTPException(401, "任务凭证无效或已过期")
    return j


@router.get("/{uid}")
def progress(uid: UUID, request: Request, db: Raw):
    j = scoped(db, uid, request)
    return {
        "id": uid,
        "fingerprint": j.fingerprint,
        "receipt": j.receipt,
        "upload": j.upload,
        "offset": j.upload.get("offset", 0),
    }


@router.post("/{uid}/events")
def callback(uid: UUID, data: Receipt, request: Request, db: Raw):
    j = scoped(db, uid, request)
    try:
        event = generator._receipt(data.model_dump(exclude_none=True), spec(j))
    except ValueError:
        raise HTTPException(422, "请核对回执") from None
    receive(db, j, event)
    db.commit()
    return {"id": uid}


def checksum(path):
    with path.open("rb") as src:
        return file_digest(src, "sha256").hexdigest()


@router.put("/{uid}/result")
async def upload(uid: UUID, request: Request, db: Raw):
    """The DB offset is durable. An uncommitted file tail can be overwritten on resume."""
    match = re.fullmatch(r"bytes (\d{1,10})-(\d{1,10})/(\d{1,10})", request.headers.get("content-range", ""))
    sha = request.headers.get("x-content-sha256", "")
    if not match or not re.fullmatch("[0-9a-f]{64}", sha):
        raise HTTPException(422, "请提供分片范围和文件摘要")
    start, end, size = map(int, match.groups())
    if not start <= end < size <= MAX_FILE or end - start >= 4 * 1024**2:
        raise HTTPException(413, "文件或分片过大")
    # Authenticate before accepting a body, then re-check revocation under lock.
    scoped(db, uid, request)
    db.rollback()
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > end - start + 1:
            raise HTTPException(413, "分片过大")
    if len(body) != end - start + 1:
        raise HTTPException(422, "分片长度不符")
    j = scoped(db, uid, request)
    offset = j.upload.get("offset", 0)
    if start > offset or (j.upload and (size, sha) != (j.upload["size"], j.upload["checksum"])):
        raise HTTPException(409, "请核对上传进度和文件摘要")
    dest = path(uid, "result.part")
    if start < offset:
        if j.checksum:
            dest = path(uid)
        with dest.open("rb") as f:
            f.seek(start)
            if end >= offset or f.read(len(body)) != body:
                raise HTTPException(409, "分片与已接收文件不一致")
        return {"offset": offset}
    if j.state not in {"提交中", "生成中", "待核账"} or j.receipt.get("status") in ("failed", "succeeded"):
        raise HTTPException(409, "该任务已结束")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("r+b" if offset else "wb") as f:
        f.seek(start)
        f.write(body)
        f.truncate()
        f.flush()
        os.fsync(f.fileno())
    if end + 1 == size and checksum(dest) != sha:
        raise HTTPException(409, "文件摘要不符")
    j.upload = {"checksum": sha, "size": size, "offset": end + 1}
    db.commit()
    return {"offset": end + 1}


def collect(db, j):
    files = {}
    remaining = MAX_FILE
    if j.parent_id:
        parent = db.get(Job, j.parent_id)
        src = path(j.parent_id)
        if src.stat().st_size > remaining or checksum(src) != parent.checksum:
            raise ValueError
        files["parent.mp4"] = src.read_bytes()
        remaining -= len(files["parent.mp4"])
    for i, ref in enumerate(j.inputs["references"]):
        item = db.get(Resource, UUID(ref["resource_id"]))
        if not item or item.project_id != j.project_id or item.archived:
            raise ValueError
        photo = next(p for p in item.photos if p["id"] == ref["photo_id"])
        suffix = Path(photo["path"]).suffix.lower()
        if suffix not in (".jpeg", ".jpg", ".png", ".webp"):
            raise ValueError
        with photo_stream(db, item, photo) as source:
            blob = source.read(remaining + 1)
        remaining -= len(blob)
        if remaining < 0 or sha256(blob).hexdigest() != ref["checksum"]:
            raise ValueError
        files[f"reference-{i}{suffix}"] = blob
    return files


def stale(db, j, cfg):
    shot = db.get(Shot, j.shot_id, with_for_update={"read": True})
    ep = db.get(Episode, shot.board_id)
    project = db.get(Project, j.project_id)
    if shot.archived or ep.archived or project.archived or not authorized(db, j) or j.expires <= now():
        return "授权失效，请重新确认"
    if origins.snapshot(shot)["fingerprint"] != j.inputs["fingerprint"]:
        return "制作输入已变更"
    if not available(j, cfg) or generator.quote(spec(j)) != j.quote:
        return "执行器或报价已变更"
    return ""


def claim(db):
    j = db.scalar(
        select(Job)
        .where(Job.wake <= now())
        .order_by(Job.wake, Job.created, Job.choice)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if not j:
        return None
    cfg = generator.describe()
    token = None
    files = {}
    if j.state == "排队中":
        reason = stale(db, j, cfg)
        if not reason:
            try:
                files = collect(db, j)
            except (OSError, RuntimeError, ValueError, StopIteration, KeyError, HTTPException):
                reason = "请核对参考图及候选原件"
        if reason:
            genledger.release(db, j.project_id, j.id, reason)
            transition(j, "待复核", "系统", "暂停提交", reason)
            j.approver_id = j.expires = None
            j.config = {**j.config, "approver": ""}
            return False
        transition(j, "提交中", "系统", "提交生成")
        if cfg["mode"] == "http":
            token = ""
            if os.getenv("STUDIO_GENERATOR_CALLBACK_BASE"):
                token = secrets.token_urlsafe(32)
                j.token_hash = digest(token)
            j.expires = now() + timedelta(hours=1)
        else:
            j.expires = None
    elif j.state == "取回中":
        if not available(j, cfg) and not j.upload:
            transition(j, "取回失败", "系统", "请检查原执行器配置")
            return False
    elif j.state in ("生成中", "提交中"):
        if j.config["mode"] == "local":
            genledger.release(db, j.project_id, j.id, "本地生成中断")
            transition(j, "失败", "系统", "本地生成中断")
            return False
        if not available(j, cfg) or not cfg["lookup"]:
            pending(db, j, "无法确认执行结果，请核对原单")
            return False
    else:
        raise RuntimeError("Unknown dispatch state")
    j.lease = uuid4()
    j.wake = now() + timedelta(minutes=5)
    # Files and the secret are never persisted in the payload or audit log.
    return j.id, j.lease, spec(j), token, files, cfg, j.state, j.external_id, j.upload, j.receipt


def verified(file, expected):
    if file.stat().st_size > generator.MAX_VIDEO:
        raise ValueError
    with file.open("rb") as stream:
        validate_file(stream, "video", ".mp4")
    value = checksum(file)
    if expected and value != expected:
        raise ValueError
    return value


def process_one():
    with Session(engine()) as db:
        item = claim(db)
        db.commit()
    if not item:
        return item is False
    uid, lease, payload, token, files, cfg, state, ext, upload, receipt = item
    temp = path(uid, str(lease) + ".mp4")
    result = None
    source = temp
    value = None
    try:
        try:
            if state == "取回中":
                if upload:
                    source = path(uid, "result.part")
                    if not source.exists():  # Crash after rename, before the final commit
                        source = path(uid)
                else:
                    temp.parent.mkdir(parents=True, exist_ok=True)
                    generator.download(payload, ext, temp)
                value = verified(source, receipt.get("sha256") or upload.get("checksum"))
            elif cfg["mode"] == "local":
                temp.parent.mkdir(parents=True, exist_ok=True)
                generator.render(payload, files, temp)
                value = verified(temp, None)
                result = {
                    "seq": 1,
                    "external_id": str(uid),
                    "status": "succeeded",
                    "actual": payload["quote"],
                    "sha256": value,
                }
            elif token is not None:
                try:
                    result = generator.submit(payload, files, token)
                except generator.GeneratorError:
                    if cfg["lookup"]:
                        result = generator.lookup(payload)
            else:
                result = generator.lookup(payload)
        except Exception as error:  # noqa: BLE001 - keep the worker alive without logging secrets
            # Never put vendor bodies, URLs or local paths in the activity feed or logs.
            log.warning("Generation %s: %s", uid, type(error).__name__)
        with Session(engine()) as db:
            j = db.get(Job, uid, with_for_update=True)
            if not j or j.lease != lease:
                return True  # A newer callback/worker has already advanced this order.
            if result:
                try:
                    receive(db, j, result)
                except HTTPException:
                    db.rollback()
                    j = db.get(Job, uid, with_for_update=True)
                    if j and j.lease == lease:
                        pending(db, j, "回执与原单不一致")
                if j and j.lease == lease:  # Identical or stale query result
                    j.lease = None
                    j.wake = now() + timedelta(seconds=10)
            elif state != "取回中":
                if cfg["mode"] == "local":
                    genledger.release(db, j.project_id, j.id, "本地生成失败")
                    transition(j, "失败", "系统", "本地生成失败")
                else:
                    pending(db, j, "无法确认执行结果，请核对原单")
            if value and j.state == "取回中":
                source.replace(path(uid))
                j.checksum = value
                transition(j, "成功", "系统", "已验收文件")
            elif state == "取回中":
                transition(j, "取回失败", "系统", "请检查原单文件和摘要")
            db.commit()
    finally:
        temp.unlink(missing_ok=True)
    return True


def loop(stop):
    while not stop.is_set():
        try:
            if process_one():
                continue
        except Exception as error:  # noqa: BLE001 - keep the worker alive without logging secrets
            log.warning("Generation worker: %s", type(error).__name__)
        stop.wait(1)


@contextmanager
def worker():
    stop = Event()
    thread = Thread(target=loop, args=(stop,), name="studio-generation", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=3)
