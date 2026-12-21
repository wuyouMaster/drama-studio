"""Narrow, project-scoped production API for automation clients."""

import json
from datetime import UTC, datetime
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import batches, storage, transfers
from .access import activity
from .api_keys import ApiDB, Scope
from .catalog import ResourceData, check_images, codes_for, photo_file, project_for, save_photo, set_fields
from .distribution import license_notice
from .ink import Drawing
from .library import resolve_asset
from .media import Slot, add_version
from .models import (
    ApiKey,
    ApiReceipt,
    Asset,
    Board,
    Episode,
    MediaVersion,
    Project,
    Resource,
    ReviewEvent,
    Scene,
    Shot,
    ShotResource,
)
from .studio import Code, FormData, ShotData, apply_shot, guard, lock_episode, lock_target

PREFIX = "/api/v1/ai"
docs = APIRouter(prefix=PREFIX)
RequestID = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        pattern=r"^[a-zA-Z0-9_.:-]{1,100}$",
        description="一次操作一个唯一值。网络超时请原样重试，同一项目密钥下不可复用给不同内容。",
    ),
]


class Failure(BaseModel):
    code: str
    detail: str
    fields: list[str]


errors = {
    401: "invalid_token",
    403: "access_denied",
    404: "not_found",
    409: "conflict",
    413: "size_limit",
    422: "invalid_input",
}


class AgentRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                fields = [".".join(map(str, e["loc"])) + " " + e["msg"] for e in exc.errors()]
                return JSONResponse({"code": "invalid_input", "detail": "请按 OpenAPI 检查字段", "fields": fields}, 422)
            except HTTPException as exc:
                return JSONResponse(
                    {"code": errors.get(exc.status_code, "request_failed"), "detail": exc.detail, "fields": []},
                    exc.status_code,
                    headers=exc.headers,
                )

        return handle


router = APIRouter(
    prefix=PREFIX,
    route_class=AgentRoute,
    tags=["AI 制作"],
    responses={status: {"model": Failure, "description": code} for status, code in errors.items()},
)


@docs.get("/openapi.json", include_in_schema=False)
def schema(request: Request):
    return get_openapi(
        title="织光 · Drama Studio · AI 接入",
        version="1.0.0",
        license_info={"name": "MITNC-1.0", "identifier": "LicenseRef-MITNC-1.0"},
        description="织光是 AI 原生影像创作与协作平台。使用单项目 Bearer 密钥。从 getProject 开始，使用返回的 ID。除上传准备及分片接口外，业务写入必须提供 Idempotency-Key。操作示例见 /api/v1/ai/guide.md。",
        routes=router.routes,
        servers=[{"url": str(request.base_url).rstrip("/")}],
    )


@docs.get("/guide.md", include_in_schema=False, response_class=PlainTextResponse)
def guide():
    return Path(__file__).with_name("guide.md").read_text(encoding="utf-8")


@docs.get("/studio_cli.py", include_in_schema=False, response_class=PlainTextResponse)
def cli():
    script = Path(__file__).with_name("studio_cli.py").read_bytes()
    notice = b"\n".join(b"# " + line for line in license_notice().splitlines())
    return PlainTextResponse(
        script + b"\n" + notice + b"\n", headers={"Content-Disposition": 'attachment; filename="studio_cli.py"'}
    )


@router.put("/mcp-activity", status_code=204, include_in_schema=False)
def mcp_activity(request: Request, db: ApiDB):
    # Both scopes may report their own stdio activity. Only the private ASGI
    # adapter records HTTP. Never accept an ID, timestamp or transport from clients.
    now = datetime.now(UTC)
    key = db.scalar(
        select(ApiKey)
        .where(ApiKey.id == db.info["api_key"].id, ~ApiKey.revoked, ApiKey.expires > now)
        .with_for_update(skip_locked=True)
    )
    if key:
        key.last_mcp_at = now
        key.last_mcp_transport = "http" if getattr(request.app.state, "mcp_http", False) else "stdio"
        db.commit()


def project(db):
    return db.info["api_key"].project_id


class EpisodeInfo(BaseModel):
    id: str
    number: int
    title: str
    revision: int


class Workspace(BaseModel):
    key_id: UUID
    id: str
    title: str
    scope: Scope
    fps: int
    episodes: list[EpisodeInfo]


@router.get("/project", operation_id="getProject", summary="读取密钥绑定的项目、权限和工作稿分集")
def workspace(db: ApiDB) -> Workspace:
    p = db.get(Project, project(db))
    rows = db.execute(
        select(Episode, Board.subtitle)
        .join(Board)
        .where(Episode.project_id == p.id, ~Episode.archived)
        .order_by(Episode.number)
    )
    return {
        "id": p.id,
        "title": p.title,
        "key_id": db.info["api_key"].id,
        "scope": db.info["api_key"].scope,
        "fps": 24,
        "episodes": [{"id": e.board_id, "number": e.number, "title": t, "revision": e.revision} for e, t in rows],
    }


def episode_for(db, eid):
    ep = db.get(Episode, eid)
    if not ep or ep.project_id != project(db) or ep.archived:
        raise HTTPException(404, "未找到可用分集")
    return ep


def shot_for(db, sid):
    shot = db.get(Shot, sid)
    if not shot or shot.archived:
        raise HTTPException(404, "未找到可用镜头")
    return shot, episode_for(db, shot.board_id)


def resource_for(db, rid, lock=False):
    q = select(Resource).where(Resource.id == rid, Resource.project_id == project(db), ~Resource.archived)
    r = db.scalar(q.with_for_update() if lock else q)
    if not r:
        raise HTTPException(404, "未找到可用资产")
    return r


class ShotInfo(BaseModel):
    id: UUID
    code: str
    scene: str
    frames: int
    action: str
    available_slots: list[Slot] = Field(description="已有素材的类型，包含待审核和未采用版本。空数组表示尚未上传。")


class ShotList(BaseModel):
    revision: int
    scenes: dict[str, str]
    shots: list[ShotInfo]


@router.get("/episodes/{episode_id}/shots", operation_id="listShots", summary="按分集查询场次和镜头，可精确匹配镜号")
def list_shots(episode_id: str, db: ApiDB, code: Code | None = None) -> ShotList:
    ep = episode_for(db, episode_id)
    q = select(Shot).where(Shot.board_id == episode_id, ~Shot.archived)
    if code:
        q = q.where(Shot.code == code)
    slots = {}
    for sid, slot in db.execute(
        select(MediaVersion.shot_id, MediaVersion.slot)
        .where(MediaVersion.shot_id.in_(q.with_only_columns(Shot.id)))
        .distinct()
        .order_by(MediaVersion.slot)
    ):
        slots.setdefault(sid, []).append(slot)
    scenes = db.scalars(select(Scene).where(Scene.board_id == episode_id).order_by(Scene.position))
    return {
        "revision": ep.revision,
        "scenes": {s.code: s.info["title"] for s in scenes},
        "shots": [
            {
                "id": s.id,
                "code": s.code,
                "scene": s.info["场"],
                "frames": s.info["净帧"],
                "action": s.info.get("动作", ""),
                "available_slots": slots.get(s.id, []),
            }
            for s in db.scalars(q.order_by(Shot.position))
        ],
    }


class Photo(BaseModel):
    id: UUID
    name: str
    url: str


class Reference(ResourceData):
    id: UUID
    revision: int
    photos: list[Photo]


@router.get("/resources", operation_id="listResources", summary="列出人物、场景和道具，首张图是封面")
def references(db: ApiDB, code: Code | None = None) -> list[Reference]:
    q = select(Resource).where(Resource.project_id == project(db), ~Resource.archived)
    if code:
        q = q.where(Resource.code == code.upper())
    return [
        {
            "id": r.id,
            "code": r.code,
            "name": r.name,
            "kind": r.kind,
            "revision": r.revision,
            "description": r.description,
            "continuity": r.continuity,
            "photos": [
                {"id": i["id"], "name": i["name"], "url": f"{PREFIX}/resources/{r.id}/photos/{i['id']}"}
                for i in r.photos
            ],
        }
        for r in db.scalars(q.order_by(Resource.code))
    ]


binary = {200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}}


@router.get(
    "/resources/{resource_id}/photos/{photo_id}",
    operation_id="getPhoto",
    summary="下载参考图原图",
    response_class=FileResponse,
    responses=binary,
)
def picture(resource_id: UUID, photo_id: UUID, db: ApiDB):
    resource_for(db, resource_id)
    return photo_file(resource_id, photo_id, db)


class Version(BaseModel):
    input_check: bool = False
    processing: str | None = None
    id: UUID
    slot: Slot
    number: int
    active: bool
    review: str | None
    name: str
    note: str
    url: str


def version(v):
    return Version(
        input_check=v.input_check,
        processing=v.processing,
        id=v.id,
        slot=v.slot,
        number=v.number,
        active=v.active,
        review=v.review,
        name=v.name,
        note=v.note,
        url=f"{PREFIX}/versions/{v.id}/file",
    )


class Comment(BaseModel):
    version_id: UUID
    action: str
    message: str
    time_ms: int | None
    drawing: Drawing | None = None


class Brief(BaseModel):
    inputs: dict
    shot_revision: int
    id: UUID
    episode_id: str
    revision: int
    code: str
    script: dict[str, str | int | None]
    resources: list[UUID]
    versions: list[Version]
    feedback: list[Comment]


@router.get(
    "/shots/{shot_id}", operation_id="getShot", summary="读取最新分集修订号、分镜要求、关联资产、素材版本和审核意见"
)
def brief(shot_id: UUID, db: ApiDB) -> Brief:
    shot, ep = shot_for(db, shot_id)
    linked = db.scalars(
        select(ShotResource.resource_id)
        .join(Resource)
        .where(ShotResource.shot_id == shot.id, ~Resource.archived, Resource.project_id == project(db))
    )
    versions = db.scalars(
        select(MediaVersion).where(MediaVersion.shot_id == shot.id).order_by(MediaVersion.number.desc())
    )
    history = db.scalars(
        select(ReviewEvent)
        .join(MediaVersion, ReviewEvent.version_id == MediaVersion.id)
        .where(MediaVersion.shot_id == shot.id)
        .order_by(ReviewEvent.id)
    )
    return {
        "id": shot.id,
        "episode_id": ep.board_id,
        "inputs": batches.snapshot(shot),
        "shot_revision": shot.revision,
        "revision": ep.revision,
        "code": shot.code,
        "script": {k: v for k, v in shot.info.items() if k in ShotData.model_fields and isinstance(v, (str, int))},
        "resources": list(linked),
        "versions": [version(v) for v in versions],
        "feedback": [
            {
                "version_id": h.version_id,
                "action": h.action,
                "message": h.message,
                "time_ms": h.time_ms,
                "drawing": h.drawing,
            }
            for h in history
        ],
    }


@router.get(
    "/versions/{version_id}/file",
    operation_id="getVersionFile",
    summary="下载分镜素材版本",
    response_class=FileResponse,
    responses=binary,
)
def download(version_id: UUID, db: ApiDB):
    v = db.get(MediaVersion, version_id)
    if not v:
        raise HTTPException(404, "未找到素材版本")
    shot_for(db, v.shot_id)
    asset = db.get(Asset, v.asset_id)
    board = db.get(Board, asset.board_id)
    if board.project_id != project(db):
        raise HTTPException(404, "素材不可用")
    if response := storage.redirect(asset.path):
        return response
    try:
        path = resolve_asset(Path(board.root), asset.path)
    except (OSError, RuntimeError):
        raise HTTPException(404, "素材源文件不可用") from None
    return FileResponse(path, filename=v.name, headers={"X-Content-Type-Options": "nosniff"})


class Receipt(BaseModel):
    request_id: str
    action: str
    id: UUID = Field(description="目标资产、镜头或交付批次的 ID")
    code: str
    revision: int = Field(description="操作完成时的资产或分集修订号，重放时不代表当前值")
    versions: list[Version] = Field(default_factory=list)
    photos: list[UUID] = Field(default_factory=list)


@router.get("/receipts/{request_id}", operation_id="getReceipt", summary="按本密钥使用的 Idempotency-Key 获取成功回执")
def find_receipt(request_id: str, db: ApiDB) -> Receipt:
    item = db.get(ApiReceipt, (db.info["api_key"].id, request_id))
    if not item:
        raise HTTPException(404, "暂无成功回执，请使用原请求和相同的 Idempotency-Key 重试")
    return item.result


def submit(db, request_id, action, target, data, files, perform):
    uploads = []
    for slot, f in files:
        if isinstance(f.file, storage.ObjectReader):
            checksum = f"oss:{f.file.etag}:{f.size}"
        else:
            checksum = file_digest(f.file, "sha256").hexdigest()
        f.file.seek(0)
        uploads.append((slot, f.filename, checksum))
    payload = json.dumps([action, str(target), data, uploads], sort_keys=True, default=str)
    fingerprint = sha256(payload.encode()).hexdigest()
    kid = db.info["api_key"].id
    old = db.get(ApiReceipt, (kid, request_id))
    if old:
        if old.fingerprint != fingerprint:
            raise HTTPException(409, "Idempotency-Key 已被不同的请求使用，请先查询原回执")
        return old.result
    with storage.media_transaction(db) as cleanup:
        result = Receipt(request_id=request_id, action=action, **perform(cleanup))
        db.add(
            ApiReceipt(
                key_id=kid, request_id=request_id, fingerprint=fingerprint, result=result.model_dump(mode="json")
            )
        )
        return result


@router.post(
    "/resources", operation_id="createResource", summary="新建人物、场景或道具，可再用 appendPhotos 添加参考图"
)
def create_resource(data: ResourceData, db: ApiDB, request_id: RequestID) -> Receipt:
    def perform(cleanup):
        key = project(db)
        project_for(db, key, True)
        item = Resource(id=uuid4(), project_id=key, photos=[])
        set_fields(item, data, codes_for(db, key))
        db.add(item)
        db.flush()
        return {"id": item.id, "code": item.code, "revision": item.revision}

    return submit(db, request_id, "新建资产", project(db), data.model_dump(), [], perform)


class UploadGrant(BaseModel):
    url: str
    fields: dict[str, str]
    ticket: str


class Grants(BaseModel):
    uploads: list[UploadGrant]


@router.post("/uploads", operation_id="prepareUploads", summary="按顺序签发 OSS 表单，空列表表示使用普通上传")
def prepare_uploads(
    db: ApiDB, files: Annotated[list[storage.UploadSpec], Field(min_length=1, max_length=50)]
) -> Grants:
    return storage.plan(db, project(db), files)


@router.post("/resources/{resource_id}/photos", operation_id="appendPhotos", summary="追加参考图，保留已有封面")
def append_photos(
    resource_id: UUID,
    revision: Annotated[int, Query(ge=1, description="资产 revision")],
    db: ApiDB,
    request_id: RequestID,
    image: Annotated[
        list[UploadFile], File(default_factory=list, description="重复 image 字段，最多 50 张，共 256 MB，单张 32 MB")
    ],
    staged: Annotated[str, Form(description="直传时改传 ticket 数组的 JSON 字符串")] = "",
) -> Receipt:
    image = storage.images(db, project(db), staged, image)
    if not image:
        raise HTTPException(422, "缺少参考图")
    check_images(image)

    def perform(cleanup):
        item = guard(resource_for(db, resource_id, True), revision)
        cfg = storage.for_project(db, item.project_id)
        photos = [save_photo(item, f, cleanup, cfg) for f in image]
        item.photos = item.photos + photos
        return {"id": item.id, "code": item.code, "revision": item.revision, "photos": [p["id"] for p in photos]}

    return submit(db, request_id, "追加参考图", resource_id, revision, [("image", f) for f in image], perform)


class NewShot(FormData):
    revision: int = Field(ge=1, description="分集 revision")
    shot: ShotData = Field(description="净帧按 24 fps 计算。仅新场号需要场次对象，其中 title 必填。")
    resource_ids: list[UUID] = Field(default_factory=list, max_length=100)


class AddLinks(FormData):
    shot_revision: int | None = Field(None, ge=1)
    revision: int = Field(ge=1, description="分集 revision")
    resource_ids: list[UUID] = Field(min_length=1, max_length=100)


def attach(db, ep, shot, ids):
    for rid in sorted(set(ids)):
        resource_for(db, rid, True)
        if not db.get(ShotResource, (shot.id, rid)):
            db.add(ShotResource(shot_id=shot.id, resource_id=rid, basis="AI 关联"))
    activity(db, ep.project_id, "新增分镜" if shot.revision == 1 else "关联资产", shot.id, code=shot.code)
    return {"id": shot.id, "code": shot.code, "revision": ep.revision}


@router.post("/episodes/{episode_id}/shots", operation_id="createShot", summary="创建分镜，可同时创建场次并关联资产")
def create_shot(episode_id: str, data: NewShot, db: ApiDB, request_id: RequestID) -> Receipt:
    def perform(cleanup):
        episode_for(db, episode_id)
        ep = lock_episode(db, episode_id, data.revision)
        shot = apply_shot(db, episode_id, data.shot)
        db.flush()
        return attach(db, ep, shot, data.resource_ids)

    return submit(db, request_id, "新建分镜", episode_id, data.model_dump(), [], perform)


def lock_shot(db, sid, revision, shot_revision=None):
    _, ep = shot_for(db, sid)
    ep, shot = lock_target(db, ep.board_id, sid, revision, shot_revision)
    return shot, ep


@router.post("/shots/{shot_id}/resources", operation_id="linkResources", summary="给分镜追加关联，保留原有关联")
def link(shot_id: UUID, data: AddLinks, db: ApiDB, request_id: RequestID) -> Receipt:
    def perform(cleanup):
        shot, ep = lock_shot(db, shot_id, data.revision, data.shot_revision)
        return attach(db, ep, shot, data.resource_ids)

    return submit(db, request_id, "关联资产", shot_id, data.model_dump(exclude_none=True), [], perform)


@router.post("/batches", operation_id="prepareBatch", summary="交付前冻结一至五十镜的台词、提示词与实际参考")
def prepare_batch(data: batches.Plan, db: ApiDB, request_id: RequestID) -> Receipt:
    def perform(cleanup):
        batch = batches.prepare(db, project(db), data, request_id)
        return {"id": batch.id, "code": batch.label, "revision": 1}

    return submit(db, request_id, "准备交付批次", project(db), data.model_dump(), [], perform)


@router.get("/batches/{batch_id}", operation_id="getBatch", summary="查本人批次输入、逐镜接收回执与送审结果")
def get_batch(batch_id: UUID, db: ApiDB) -> batches.BatchInfo:
    return batches.describe(db, batches.owned(db, project(db), batch_id))


@router.post("/shots/{shot_id}/deliveries", operation_id="deliverShot", summary="交付首尾帧、音频或视频，视频自动送审")
def deliver(
    shot_id: UUID,
    revision: Annotated[int, Query(ge=1, description="getShot 返回的 revision")],
    db: ApiDB,
    request_id: RequestID,
    S: Annotated[UploadFile | None, File(description="首帧 PNG/JPEG/WebP，32 MB")] = None,
    E: Annotated[UploadFile | None, File(description="尾帧 PNG/JPEG/WebP，32 MB")] = None,
    audio: Annotated[UploadFile | None, File(description="WAV/MP3/M4A/OGG，64 MB")] = None,
    video: Annotated[UploadFile | None, File(description="MP4/WebM，1024 MB")] = None,
    note: Annotated[str, Form(max_length=500, description="制作说明，可写模型与生成任务号。返工时必填")] = "",
    staged: Annotated[str, Form(description="直传时改传 ticket 数组的 JSON 字符串")] = "",
    replaces: Annotated[UUID | None, Query(description="返工时填原视频版本 ID")] = None,
    shot_revision: Annotated[int | None, Query(ge=1, description="getShot 返回的单镜修订号，传入时以此校验")] = None,
    batch_id: Annotated[
        UUID | None, Query(description="prepareBatch 回执 ID，逐镜交一份视频，输入过期需人工核对")
    ] = None,
    job: Annotated[str, Query(max_length=120, description="外部制作任务编号")] = "",
) -> Receipt:
    """至少上传一个文件。新版本保留历史，视频须人工审核。所有文件和回执一起保存。"""
    if staged:
        _, episode = shot_for(db, shot_id)
        S, E, audio, video = storage.shots(
            db, episode.board_id, staged, {"S": S, "E": E, "audio": audio, "video": video}
        ).values()
    files = [(slot, f) for slot, f in (("S", S), ("E", E), ("audio", audio), ("video", video)) if f]
    if not files or (replaces and not video):
        raise HTTPException(422, "至少上传一个文件，返工重交需要视频")
    for slot, f in files:
        limit = 1024 if slot == "video" else 64 if slot == "audio" else 32
        if not f.size or f.size > limit * 1024**2:
            raise HTTPException(413, f"{slot} 需要非空文件，最大 {limit} MB")

    def perform(cleanup):
        if batch_id:
            if not video or len(files) != 1 or replaces:
                raise HTTPException(422, "批次仅支持逐镜交付一份新视频")
            item, receipt = batches.receive(db, project(db), batch_id, shot_id, video, note, job, cleanup)
            return {
                "id": shot_id,
                "code": item.origin["script"].get("镜号") or db.get(Shot, shot_id).code,
                "revision": receipt["revision"],
                "versions": [version(item)],
            }
        shot, ep = lock_shot(db, shot_id, revision, shot_revision)
        if (
            video
            and not replaces
            and db.scalar(
                select(MediaVersion.id)
                .where(
                    MediaVersion.shot_id == shot_id,
                    MediaVersion.slot == "video",
                    MediaVersion.review.in_(["待返工", "返工中"]),
                )
                .limit(1)
            )
        ):
            raise HTTPException(409, "请先用 getShot 核对返工意见，设置 replaces 并填写 note 重交")
        versions = [
            version(add_version(db, ep, shot, slot, f, note, cleanup, replaces if slot == "video" else None, job=job))
            for slot, f in files
        ]
        return {"id": shot.id, "code": shot.code, "revision": ep.revision, "versions": versions}

    params = [revision, note, replaces]
    if shot_revision is not None:
        params.append(shot_revision)
    if batch_id or job:
        params.extend([batch_id, job])
    return submit(db, request_id, "交付素材", shot_id, params, files, perform)


@router.post("/transfers", operation_id="beginMultipart", summary="按文件校验值创建或续传，返回缺少的分片")
def begin_multipart(data: transfers.Start, db: ApiDB) -> transfers.Progress:
    return transfers.start(data, db)


@router.post(
    "/transfers/{uid}/parts/{number}",
    operation_id="sendPart",
    summary="上传本地缺少的分片，有签名地址时直接 PUT 到 OSS",
)
def send_part(uid: UUID, number: int, file: UploadFile, db: ApiDB) -> dict:
    return transfers.put_part(uid, number, file, db)


@router.post("/transfers/{uid}/complete", operation_id="finishMultipart", summary="合并分片并返回 staged 使用的凭证")
def finish_multipart(uid: UUID, db: ApiDB) -> transfers.Completed:
    return transfers.complete(uid, db)
