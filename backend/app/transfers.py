"""Durable 4 MiB parts. Finishing a transfer never creates a production version."""

import base64
import errno
import hashlib
import json
import os
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import alibabacloud_oss_v2 as oss
from fastapi import APIRouter, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from . import storage
from .access import MAKE, Database, require
from .episodes import media_dir
from .models import Episode, Project, Transfer

CHUNK = 4 * storage.MB
router = APIRouter(prefix="/api/v1/storage/transfers", tags=["分片续传"])


class Start(BaseModel):
    project: str | None = None
    episode: str | None = None
    file: storage.UploadSpec
    md5: list[Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]] = Field(
        min_length=1, max_length=256, description="每 4 MiB 一个分片，按顺序提交小写十六进制 MD5，末片可短于 4 MiB"
    )


class Part(BaseModel):
    number: int
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)


class Progress(BaseModel):
    id: UUID
    missing: list[Part]
    size: int
    expires: datetime


class Completed(BaseModel):
    ticket: str


def target(cfg):
    return cfg.endpoint + "/" + cfg.prefix if cfg.mode == "oss" and cfg.direct else "server"


def local(t):
    return media_dir() / ".transfers" / str(t.id)


def key(t):
    return t.target.split("/", 3)[3] + "/staging/" + str(t.id) + Path(t.spec["name"]).suffix.lower()


def remote(cfg, t):
    return {"bucket": cfg.bucket, "key": key(t), "upload_id": t.upload_id}


def get_transfer(db, uid):
    t = db.get(Transfer, uid, with_for_update=True)
    if not t or t.owner != storage.binding(db, t.project_id) or t.expires <= datetime.now(UTC):
        raise HTTPException(404, "上传记录已过期或不可访问，请重新选择文件")
    require(db, t.project_id, MAKE)
    cfg = storage.for_project(db, t.project_id)
    if target(cfg) != t.target:
        raise HTTPException(409, "存储设置已切换，请重新选择文件")
    return t, cfg


def size(t, n):
    return min(CHUNK, t.spec["size"] - (n - 1) * CHUNK)


@contextmanager
def local_errors():
    try:
        yield
    except FileNotFoundError as error:
        raise HTTPException(409, "仍有分片未上传，请续传") from error
    except OSError as error:
        if error.errno in (errno.ENOSPC, errno.EDQUOT):
            raise HTTPException(507, "服务器临时空间不足，请联系管理员") from error
        raise HTTPException(503, "存储暂不可用，请检查连接和权限") from error


def intact(t, source):
    """A restored database can remember chunks that no longer exist on disk."""
    good = []
    for n in sorted(t.received):
        source.seek((n - 1) * CHUNK)
        block = source.read(size(t, n))
        if len(block) == size(t, n) and hashlib.md5(block, usedforsecurity=False).hexdigest() == t.digests[n - 1]:
            good.append(n)
    return good


class LostUpload(HTTPException):
    def __init__(self):
        super().__init__(409, "分片校验失败，请重传")


def service_error(exc):
    if isinstance(exc, oss.exceptions.OperationError):
        exc = exc.unwrap()
    return exc if isinstance(exc, oss.exceptions.ServiceError) else None


def remote_tag(cfg, t):
    """Only a confirmed missing or invalid object allows replacing a transfer."""
    with storage.cloud_errors():
        try:
            head = storage.client(cfg).head_object(oss.HeadObjectRequest(bucket=cfg.bucket, key=key(t)))
        except oss.exceptions.BaseError as exc:
            error = service_error(exc)
            if error and error.status_code == 404 and error.code != "NoSuchBucket":
                raise LostUpload from exc
            raise
        if head.content_length != t.spec["size"]:
            raise LostUpload
        if not head.etag:
            raise HTTPException(502, "OSS 分段读取失败")
        return head.etag


def verified_remote(cfg, t):
    # The OSS reader pins both Range GET and server-side CopyObject to this
    # exact ETag. For merged objects received stores that proof, not part IDs.
    source = storage.ObjectReader(cfg, key(t), t.spec["size"], keep=True)
    proof = [{"verified_etag": source.etag}]
    if t.received != proof:
        for n, digest in enumerate(t.digests, 1):
            block = source.read(size(t, n))
            if len(block) != size(t, n) or hashlib.md5(block, usedforsecurity=False).hexdigest() != digest:
                raise LostUpload
        source.seek(0)
        t.received = proof
    return source


def list_remote(cfg, t):
    with storage.cloud_errors():
        client = storage.client(cfg)
        try:
            result = client.list_parts(oss.ListPartsRequest(**remote(cfg, t), max_parts=1000))
        except oss.exceptions.BaseError as exc:
            error = service_error(exc)
            if not error or error.status_code != 404 or error.code != "NoSuchUpload":
                raise
            # OSS may have merged the parts just before a disconnect or DB restart.
            remote_tag(cfg, t)
            t.complete = True
            return {}
        return {
            p.part_number: p.etag
            for p in result.parts or []
            if 1 <= p.part_number <= len(t.digests) and p.size == size(t, p.part_number)
        }


def missing(cfg, t, existing):
    if t.complete:
        return []
    todo = []
    for n, digest in enumerate(t.digests, 1):
        if n in existing:
            continue
        if t.upload_id:
            with storage.cloud_errors():
                grant = storage.client(cfg).presign(
                    oss.UploadPartRequest(
                        **remote(cfg, t), part_number=n, content_md5=base64.b64encode(bytes.fromhex(digest)).decode()
                    ),
                    expires=timedelta(minutes=30),
                )
            todo.append(Part(number=n, url=grant.url, headers=grant.signed_headers))
        else:
            todo.append(Part(number=n))
    return todo


@router.post("")
def start(data: Start, db: Database) -> Progress:
    owner = db.info.get("api_key")
    pid = owner.project_id if owner else data.project
    if data.episode:
        ep = db.get(Episode, data.episode)
        if not ep or ep.archived or (pid and pid != ep.project_id):
            raise HTTPException(404, "分集不可用")
        pid = ep.project_id
    if not pid or data.project and pid != data.project:
        raise HTTPException(422, "请核对项目")
    require(db, pid, MAKE)
    cfg = storage.for_project(db, pid)
    storage.validate_spec(data.file)
    if len(data.md5) != (data.file.size + CHUNK - 1) // CHUNK:
        raise HTTPException(422, "分片数量和文件大小不符")
    who = storage.binding(db, pid)
    spec = data.file.model_dump()
    fingerprint = hashlib.sha256(json.dumps([who, target(cfg), spec, data.md5], sort_keys=True).encode()).hexdigest()
    db.execute(text("SELECT pg_advisory_xact_lock(:lock)"), {"lock": int(fingerprint[:15], 16)})
    t = db.scalar(select(Transfer).where(Transfer.fingerprint == fingerprint).with_for_update())
    now = datetime.now(UTC)
    existing = {}
    if t and t.upload_id and t.expires > now:
        try:
            if not t.complete:
                existing = list_remote(cfg, t)
            if t.complete and t.received != [{"verified_etag": remote_tag(cfg, t)}]:
                verified_remote(cfg, t).close()
        except LostUpload:
            # A completed multipart ID cannot be reused. Retire the old
            # staging key for normal cleanup and issue an independent one.
            t.expires = now
            t.complete = True
    if t and t.expires <= now:
        t.fingerprint = str(t.id)
        db.flush()
        t = None
    new_path = None
    if t is None:
        # Hold the project until the staging file has a committed owner. Resumes already lock the transfer.
        if not db.scalar(select(Project.id).where(Project.id == pid, ~Project.archived).with_for_update(read=True)):
            raise HTTPException(409, "项目不可用")
        t = Transfer(
            id=uuid4(),
            fingerprint=fingerprint,
            owner=who,
            project_id=pid,
            spec=spec,
            digests=data.md5,
            target=target(cfg),
            expires=now + timedelta(hours=24),
            received=[],
        )
        if t.target != "server":
            with storage.cloud_errors():
                t.upload_id = (
                    storage.client(cfg)
                    .initiate_multipart_upload(
                        oss.InitiateMultipartUploadRequest(
                            bucket=cfg.bucket, key=key(t), content_type=storage.TYPES[Path(key(t)).suffix]
                        )
                    )
                    .upload_id
                )
        else:
            new_path = local(t)
        db.add(t)
    elif not t.upload_id:
        # Resume under the same row lock as put_part/complete. Only intact
        # chunks count, even for a ticket returned before a storage failure.
        with local_errors():
            try:
                with local(t).open("r+b") as source:
                    if source.seek(0, 2) > t.spec["size"]:
                        source.truncate(t.spec["size"])
                    t.received = intact(t, source)
            except FileNotFoundError:
                new_path = local(t)
                t.received = []
        if len(t.received) != len(t.digests):
            t.complete = False
            t.saved_path = None
        existing = set(t.received)
    progress = Progress(id=t.id, missing=missing(cfg, t, existing), size=CHUNK, expires=t.expires)
    with ExitStack() as cleanup:
        if new_path is not None:
            with local_errors():
                new_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                new_path.touch(mode=0o600, exist_ok=False)
            cleanup.callback(new_path.unlink, missing_ok=True)
        db.commit()
        cleanup.pop_all()
    return progress


@router.post("/{uid}/parts/{number}")
def put_part(uid: UUID, number: int, file: UploadFile, db: Database) -> dict:
    t, _ = get_transfer(db, uid)
    if t.complete or t.upload_id:
        raise HTTPException(409, "此上传无需提交本地分片")
    if not 1 <= number <= len(t.digests) or file.size != size(t, number):
        raise HTTPException(422, "分片位置或大小不符")
    content = file.file.read(CHUNK)
    if hashlib.md5(content, usedforsecurity=False).hexdigest() != t.digests[number - 1]:
        raise HTTPException(422, "分片校验失败，请重传")
    if number not in t.received:
        with local_errors(), local(t).open("r+b") as dst:
            dst.seek((number - 1) * CHUNK)
            dst.write(content)
            dst.flush()
            os.fsync(dst.fileno())
        t.received = [*t.received, number]
    db.commit()
    return {"number": number}


@router.post("/{uid}/complete")
def complete(uid: UUID, db: Database) -> Completed:
    t, cfg = get_transfer(db, uid)
    if not t.complete:
        parts = list_remote(cfg, t) if t.upload_id else set(t.received)
        if t.complete:
            db.commit()
            return Completed(ticket="parts:" + str(uid))
        if len(parts) != len(t.digests):
            raise HTTPException(409, "仍有分片未上传，请续传")
        if t.upload_id:
            with storage.cloud_errors():
                storage.client(cfg).complete_multipart_upload(
                    oss.CompleteMultipartUploadRequest(
                        **remote(cfg, t),
                        forbid_overwrite=True,
                        complete_multipart_upload=oss.CompleteMultipartUpload(
                            parts=[oss.UploadPart(part_number=n, etag=parts[n]) for n in sorted(parts)]
                        ),
                    )
                )
        else:
            with local_errors():
                if local(t).stat().st_size != t.spec["size"]:
                    raise HTTPException(409, "文件长度异常，请重新选择文件")
        t.complete = True
        db.commit()
    return Completed(ticket="parts:" + str(uid))


def resolve(db, project, token, slots):
    try:
        uid = UUID(token[6:])
    except ValueError:
        raise HTTPException(422, "分片凭证无效") from None
    t, cfg = get_transfer(db, uid)
    if not t.complete or t.project_id != project or t.spec["slot"] not in slots:
        raise HTTPException(422, "分片上传尚未完成或归属不匹配")
    if t.upload_id:
        source = verified_remote(cfg, t)
    else:
        with local_errors():
            source = local(t).open("rb")
            db.info.setdefault("part_streams", []).append(source)
            # Check against the upload plan before the stored version gets
            # its own SHA-256 checksum.
            if source.seek(0, 2) != t.spec["size"] or len(intact(t, source)) != len(t.digests):
                raise HTTPException(409, "分片校验失败，请重传")
            source.seek(0)
    if t.owner[-1] == "web":
        source.staging_record = t
    return t.spec["slot"], UploadFile(source, filename=t.spec["name"], size=t.spec["size"])


def expire(db):
    cfg = None
    for t in db.scalars(
        select(Transfer).where(Transfer.expires <= datetime.now(UTC)).limit(50).with_for_update(skip_locked=True)
    ):
        if t.upload_id and cfg is None:
            cfg = storage.settings()
        if not t.upload_id:
            local(t).unlink(missing_ok=True)
        elif t.target == target(cfg):
            if t.complete:
                storage.discard(cfg, key(t))
            else:
                try:
                    storage.client(cfg).abort_multipart_upload(oss.AbortMultipartUploadRequest(**remote(cfg, t)))
                except oss.exceptions.BaseError:
                    storage.log.warning("OSS multipart cleanup failed; check lifecycle policy")
        db.delete(t)
    db.commit()
