"""Private Alibaba Cloud OSS and authenticated CDN. Local storage is the default."""

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import tempfile
import time
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from io import BytesIO, RawIOBase
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import uuid4

import alibabacloud_oss_v2 as oss
from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .access import MAKE, Database, actor, admin, require
from .models import Episode, Project

router = APIRouter(prefix="/api/v1/storage", tags=["素材存储"])
log = logging.getLogger(__name__)
lock = Lock()
MB = 1024**2
TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
}
SECRETS = {"access_id": "OSS_ACCESS_KEY_ID", "access_secret": "OSS_ACCESS_KEY_SECRET", "cdn_key": "STUDIO_CDN_KEY"}


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)
    mode: Literal["local", "oss"] = "local"
    region: str = "cn-hangzhou"
    bucket: str = ""
    prefix: str = "drama-studio"
    direct: bool = True
    cdn: bool = False
    domain: str = ""
    ttl: int = Field(default=1800, ge=60, le=86400)
    access_id: str = Field(default="", repr=False)
    access_secret: str = Field(default="", repr=False)
    cdn_key: str = Field(default="", repr=False)

    @property
    def endpoint(self):
        return f"https://{self.bucket}.oss-{self.region}.aliyuncs.com"

    def check(self):
        if not re.fullmatch(r"[a-z][a-z0-9-]{1,39}", self.region):
            raise HTTPException(422, "地域请填写地域 ID，例如 cn-hangzhou")
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}(/[a-zA-Z0-9_-]{1,60}){0,3}", self.prefix):
            raise HTTPException(422, "目录前缀请用字母、数字、下划线和短横线，最多四层")
        if self.bucket and not re.fullmatch("[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", self.bucket):
            raise HTTPException(422, "请填写正确的 Bucket 名称")
        if self.domain and not re.fullmatch(r"([a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,63}", self.domain):
            raise HTTPException(422, "CDN 加速域名不能带协议、端口或路径")
        if self.mode == "oss":
            if not (self.bucket and self.access_id and self.access_secret):
                raise HTTPException(422, "请配置 Bucket、AccessKey ID 和 Secret")
            if self.cdn and not (self.domain and self.cdn_key):
                raise HTTPException(422, "请配置 CDN 域名和 A 类鉴权密钥")
        return self


def config_file():
    return Path(os.getenv("STUDIO_STORAGE_CONFIG", Path(__file__).resolve().parents[2] / ".local" / "storage.json"))


def stored():
    try:
        return Settings.model_validate_json(config_file().read_bytes())
    except FileNotFoundError:
        return Settings()
    except (ValidationError, OSError):
        raise HTTPException(503, "存储配置不可用，请管理员检查配置文件") from None


def effective(cfg):
    return cfg.model_copy(update={k: os.environ[v] for k, v in SECRETS.items() if os.getenv(v)})


def settings():
    return effective(stored()).check()


def for_project(db, pid):
    """Keep demo files and temporary uploads local even when the studio uses OSS."""
    project = db.get(Project, pid)
    if not project or project.archived:
        raise HTTPException(409, "项目不存在或已归档")
    return Settings() if project.is_demo else settings()


def public(cfg):
    return {
        **cfg.model_dump(exclude=set(SECRETS)),
        "configured": {k: bool(getattr(cfg, k)) for k in SECRETS},
        "managed": [k for k, v in SECRETS.items() if os.getenv(v)],
    }


def merge(data):
    old = stored()
    return data.model_copy(
        update={k: getattr(old, k) for k, v in SECRETS.items() if not getattr(data, k) or os.getenv(v)}
    )


@router.get("")
def read_config(db: Database):
    admin(db)
    return public(settings())


@router.put("")
def save_config(data: Settings, db: Database):
    admin(db)
    with lock:
        config = merge(data)
        current = effective(config).check()
        path = config_file()
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
                f.write(config.model_dump_json().encode())
            os.replace(f.name, path)
        except OSError:
            raise HTTPException(503, "无法保存配置，请检查存储配置目录权限") from None
    return public(current)


@lru_cache(maxsize=8)
def client(cfg):
    return oss.Client(
        oss.config.Config(
            region=cfg.region,
            signature_version="v4",
            credentials_provider=oss.credentials.StaticCredentialsProvider(cfg.access_id, cfg.access_secret),
            connect_timeout=5,
            readwrite_timeout=90,
            retry_max_attempts=2,
        )
    )


@contextmanager
def cloud_errors():
    try:
        yield
    except HTTPException:
        raise
    except (oss.exceptions.BaseError, OSError, ValueError) as exc:
        log.warning("OSS operation failed: %s", type(exc).__name__)
        raise HTTPException(502, "OSS 操作失败，请检查网络、地域、Bucket 和读写权限") from None


def remove(cfg, key):
    client(cfg).delete_object(oss.DeleteObjectRequest(bucket=cfg.bucket, key=key))


def discard(cfg, key):
    try:
        remove(cfg, key)
    except (oss.exceptions.BaseError, OSError, ValueError):
        log.warning("Could not clean up OSS object %s", key)


@router.post("/probe")
def probe(data: Settings, db: Database):
    admin(db)
    cfg = effective(merge(data)).model_copy(update={"mode": "oss"}).check()
    key = f"{cfg.prefix}/staging/check-{uuid4().hex}"
    with cloud_errors():
        service = client(cfg)
        service.put_object(oss.PutObjectRequest(bucket=cfg.bucket, key=key, body=b"studio", forbid_overwrite=True))
        try:
            result = service.get_object(oss.GetObjectRequest(bucket=cfg.bucket, key=key, range_header="bytes=1-3"))
            if result.body.read() != b"tud":
                raise HTTPException(502, "OSS 分段读取校验失败")
        finally:
            remove(cfg, key)
    return {"ok": True}


def download_url(cfg, key):
    if cfg.cdn:
        uri = "/" + key
        stamp = f"{int(time.time())}-{uuid4().hex}-0"
        digest = hashlib.md5(f"{uri}-{stamp}-{cfg.cdn_key}".encode(), usedforsecurity=False).hexdigest()
        return f"https://{cfg.domain}{uri}?auth_key={stamp}-{digest}"
    with cloud_errors():
        return (
            client(cfg)
            .presign(oss.GetObjectRequest(bucket=cfg.bucket, key=key), expires=timedelta(seconds=cfg.ttl))
            .url
        )


def redirect(path):
    if not path.startswith("oss://"):
        return None
    region, bucket, key = path[6:].split("/", 2)
    cfg = settings()
    if not cfg.access_id or not cfg.access_secret:
        raise HTTPException(503, "云端素材需要 OSS 凭据")
    use_cdn = cfg.mode == "oss" and cfg.cdn and (region, bucket) == (cfg.region, cfg.bucket)
    cfg = cfg.model_copy(update={"region": region, "bucket": bucket, "cdn": use_cdn}).check()
    return RedirectResponse(
        download_url(cfg, key),
        status_code=307,
        headers={"Referrer-Policy": "no-referrer", "Cache-Control": "private, no-store"},
    )


class UploadSpec(BaseModel):
    slot: Literal["S", "E", "image", "audio", "video"]
    name: str = Field(min_length=1, max_length=240)
    size: int = Field(gt=0, le=1024 * MB)


class Plan(BaseModel):
    project: str | None = None
    episode: str | None = None
    files: list[UploadSpec] = Field(min_length=1, max_length=50)


def binding(db, project):
    key = db.info.get("api_key")
    return [str(actor(db).id), project, str(key.id) if key else "web"]


def mac(secret, value):
    return hmac.digest(secret, value.encode(), "sha256")


def ticket(cfg, data):
    payload = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode()
    return payload + "." + mac(cfg.access_secret.encode(), "studio-ticket:" + payload).hex()


def validate_spec(file):
    suffix = Path(file.name).suffix.lower()
    kind = {"audio": "audio", "video": "video"}.get(file.slot, "image")
    if TYPES.get(suffix, "").split("/")[0] != kind or Path(file.name).name != file.name:
        raise HTTPException(422, "请核对媒体类型和文件名")
    if file.size > {"image": 32, "audio": 64, "video": 1024}[kind] * MB:
        raise HTTPException(413, "文件超过该类型大小上限")
    return suffix


def issue(cfg, who, file):
    suffix = validate_spec(file)
    now = datetime.now(UTC)
    day = now.strftime("%Y%m%d")
    expiry = now + timedelta(minutes=20)
    key = f"{cfg.prefix}/staging/{uuid4().hex}{suffix}"
    scope = [day, cfg.region, "oss", "aliyun_v4_request"]
    fields = {
        "key": key,
        "x-oss-signature-version": "OSS4-HMAC-SHA256",
        "x-oss-credential": "/".join([cfg.access_id, *scope]),
        "x-oss-date": now.strftime("%Y%m%dT%H%M%SZ"),
        "content-type": TYPES[suffix],
    }
    conditions = [
        {"bucket": cfg.bucket},
        *[{k: v} for k, v in fields.items()],
        ["content-length-range", file.size, file.size],
    ]
    policy = json.dumps(
        {"expiration": expiry.strftime("%Y-%m-%dT%H:%M:%SZ"), "conditions": conditions}, separators=(",", ":")
    )
    fields["policy"] = base64.b64encode(policy.encode()).decode()
    signing = ("aliyun_v4" + cfg.access_secret).encode()
    for part in scope:
        signing = mac(signing, part)
    fields["x-oss-signature"] = mac(signing, fields["policy"]).hex()
    token = ticket(cfg, [who, cfg.endpoint, key, int(expiry.timestamp()), file.model_dump()])
    return {"url": cfg.endpoint, "fields": fields, "ticket": token}


def plan(db, project, files):
    require(db, project, MAKE)
    cfg = for_project(db, project)
    if cfg.mode != "oss" or not cfg.direct:
        return {"uploads": []}
    if sum(f.size for f in files if f.slot == "image") > 256 * MB:
        raise HTTPException(413, "单批参考图不能超过 256 MB")
    return {"uploads": [issue(cfg, binding(db, project), f) for f in files]}


@router.post("/uploads")
def prepare(data: Plan, db: Database):
    project = data.project
    if data.episode:
        ep = db.get(Episode, data.episode)
        if not ep or ep.archived:
            raise HTTPException(404, "分集不可用")
        project = ep.project_id
    if not project:
        raise HTTPException(422, "缺少项目或分集")
    return plan(db, project, data.files)


class ObjectReader(RawIOBase):
    """Seekable OSS reader. PyAV can inspect the header and first frame without downloading the movie."""

    def __init__(self, cfg, key, size, keep=False):
        self.keep = keep
        self.cfg, self.key, self.size = cfg, key, size
        self.position = self.offset = 0
        self.block = b""
        with cloud_errors():
            head = client(cfg).head_object(oss.HeadObjectRequest(bucket=cfg.bucket, key=key))
            if head.content_length != size or not head.etag:
                raise HTTPException(409, "OSS 文件大小不符，请重新上传")
            self.etag = head.etag

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        target = (0, self.position, self.size)[whence] + offset
        if target < 0:
            raise ValueError
        self.position = target
        return target

    def readinto(self, buf):
        start = self.position
        if start >= self.size or not buf:
            return 0
        if not self.offset <= start < self.offset + len(self.block):
            end = min(start + max(len(buf), 512 * 1024), self.size)
            with cloud_errors():
                res = client(self.cfg).get_object(
                    oss.GetObjectRequest(
                        bucket=self.cfg.bucket,
                        key=self.key,
                        if_match=self.etag,
                        range_header=f"bytes={start}-{end - 1}",
                    )
                )
                self.block = res.body.read()
                if len(self.block) != end - start:
                    raise HTTPException(502, "OSS 分段读取失败")
            self.offset = start
        i = start - self.offset
        data = self.block[i : i + len(buf)]
        buf[: len(data)] = data
        self.position += len(data)
        return len(data)


def unpack(db, project, staged, slots):
    if not staged:
        return []
    require(db, project, MAKE)
    cfg = for_project(db, project)
    try:
        tokens = json.loads(staged)
        if not isinstance(tokens, list) or not 1 <= len(tokens) <= 50:
            raise ValueError
        if all(isinstance(t, str) and t.startswith("parts:") for t in tokens):
            from .transfers import resolve

            return [resolve(db, project, t, slots) for t in tokens]
        if cfg.mode != "oss" or not cfg.direct:
            raise HTTPException(409, "存储设置已变更，请重新上传")
        items = []
        for token in tokens:
            payload, signature = token.split(".")
            expected = mac(cfg.access_secret.encode(), "studio-ticket:" + payload).hex()
            if not hmac.compare_digest(signature, expected):
                raise ValueError
            who, endpoint, key, expiry, spec = json.loads(base64.urlsafe_b64decode(payload))
            file = UploadSpec.model_validate(spec)
            if (
                who != binding(db, project)
                or endpoint != cfg.endpoint
                or expiry <= time.time()
                or not key.startswith(cfg.prefix + "/staging/")
                or file.slot not in slots
            ):
                raise ValueError
            items.append((file, key))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(422, "直传凭证不匹配或已过期，请重新上传") from None
    return [
        (
            spec.slot,
            UploadFile(
                ObjectReader(cfg, key, spec.size, keep="api_key" in db.info), filename=spec.name, size=spec.size
            ),
        )
        for spec, key in items
    ]


def shots(db, episode, staged, files):
    if not staged:
        return files
    if any(files.values()):
        raise HTTPException(422, "同次提交不能混用直传凭证和本地文件")
    ep = db.get(Episode, episode)
    if not ep or ep.archived:
        raise HTTPException(404, "未找到分集")
    for slot, upload in unpack(db, ep.project_id, staged, files):
        if files[slot]:
            raise HTTPException(422, "同一素材类型只能提交一次")
        files[slot] = upload
    return files


def images(db, project, staged, files):
    if not staged:
        return files
    if files:
        raise HTTPException(422, "请勿混用直传凭证和本地文件")
    return [f for _, f in unpack(db, project, staged, {"image"})]


@contextmanager
def media_transaction(db):
    """Discard provisional files only while a commit is known not to have happened."""
    with ExitStack() as cleanup:
        yield cleanup
        # Constraint failures are still safe to unwind. A failed COMMIT response
        # can also mean success on the server, so never delete originals then.
        db.flush()
        cleanup.pop_all()
    try:
        db.commit()
    except Exception:
        log.warning("Media commit unconfirmed. Check the receipt and references before removing any files.")
        raise


def persist(cfg, path, source, cleanup):
    """Return the durable path, copying verified staging objects inside OSS."""
    if cfg.mode == "local":
        if isinstance(source, ObjectReader):
            raise HTTPException(409, "存储设置已变更，请重新上传")
        from shutil import copyfileobj

        path.parent.mkdir(parents=True, exist_ok=True)
        source.seek(0)
        with path.open("xb") as out:
            cleanup.callback(path.unlink, missing_ok=True)
            copyfileobj(source, out)
        if record := getattr(source, "staging_record", None):
            record.saved_path = str(path)
        return path.name
    key = f"{cfg.prefix}/media/{path.name}"
    params = {"bucket": cfg.bucket, "key": key, "content_type": TYPES.get(path.suffix, "application/octet-stream"), "forbid_overwrite": True}
    with cloud_errors():
        if isinstance(source, ObjectReader):
            if source.cfg != cfg:
                raise HTTPException(409, "存储设置已变更，请重新上传")
            client(cfg).copy_object(
                oss.CopyObjectRequest(
                    **params,
                    source_bucket=cfg.bucket,
                    source_key=source.key,
                    if_match=source.etag,
                    metadata_directive="REPLACE",
                )
            )
            if not source.keep:
                discard(cfg, source.key)
        else:
            source.seek(0)
            client(cfg).put_object(oss.PutObjectRequest(**params, body=source))
        cleanup.callback(discard, cfg, key)
    location = f"oss://{cfg.region}/{cfg.bucket}/{key}"
    if record := getattr(source, "staging_record", None):
        record.saved_path = location
    return location


def jpeg(preview):
    out = BytesIO()
    preview.save(out, "JPEG", quality=88)
    out.seek(0)
    return out
