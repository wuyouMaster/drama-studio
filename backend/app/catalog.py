from collections import defaultdict
from hashlib import file_digest
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import Field, TypeAdapter, ValidationError
from sqlalchemy import select

from . import storage
from .access import MAKE, activity, require
from .episodes import media_dir
from .library import resolve_asset
from .media import IMAGES, validate_file
from .models import Board, Episode, MediaVersion, Project, Resource, Scene, Shot, ShotResource
from .studio import Code, Database, FormData, Title, finish, guard, lock_episode, lock_target

router = APIRouter(prefix="/api/v1")


class ResourceData(FormData):
    code: Code | None = None
    kind: Literal["人物", "场景", "道具"]
    name: Title
    description: str = ""
    continuity: str = ""


def project_for(db, key, writing=False):
    require(db, key, MAKE if writing else None)
    p = db.get(Project, key, with_for_update=writing)
    if not p:
        raise HTTPException(404, "项目不存在")
    if writing and p.archived:
        raise HTTPException(409, "请先恢复项目")
    return p


def card(r):
    return {
        "id": str(r.id),
        "name": r.name,
        "kind": r.kind,
        "code": r.code,
        "cover": r.photos[0]["id"] if r.photos else None,
        "archived": r.archived,
    }


def shot_resources(db, keys, shot_ids=None):
    linked = defaultdict(list)
    query = select(ShotResource, Resource).join(Resource).join(Shot).where(Shot.board_id.in_(keys))
    if shot_ids is not None:
        query = query.where(Shot.id.in_(shot_ids))
    for link, item in db.execute(query.order_by(Resource.code)):
        linked[link.shot_id].append({**card(item), "basis": link.basis})
    return linked


@router.get("/projects/{key}/resources")
def catalog(key: str, db: Database):
    p = project_for(db, key)
    resources = list(db.scalars(select(Resource).where(Resource.project_id == key).order_by(Resource.code)))
    usage = defaultdict(list)
    for link, number, board, code, scene in db.execute(
        select(ShotResource, Episode.number, Shot.board_id, Shot.code, Shot.info["场"].as_string())
        .join(Shot, ShotResource.shot_id == Shot.id)
        .join(Episode, Shot.board_id == Episode.board_id)
        .where(Episode.project_id == key, ~Episode.archived, ~Shot.archived)
        .order_by(Episode.number, Shot.position)
    ):
        usage[link.resource_id].append(
            {"number": number, "board": board, "code": code, "scene": scene, "basis": link.basis}
        )
    return {
        "title": p.title,
        "archived": p.archived,
        "items": [
            {
                **card(r),
                "description": r.description,
                "continuity": r.continuity,
                "revision": r.revision,
                "photos": [{"id": img["id"], "name": img["name"]} for img in r.photos],
                "uses": usage[r.id],
            }
            for r in resources
        ],
    }


def resource_for(db, key, rid, revision):
    project_for(db, key, True)
    item = db.get(Resource, rid, with_for_update=True)
    if not item or item.project_id != key:
        raise HTTPException(404, "项目中未找到该资产")
    return guard(item, revision)


def check_images(files):
    if len(files) > 50 or sum(f.size or 0 for f in files) > 256 * 1024**2:
        raise HTTPException(413, "每次最多上传 50 张参考图，共计不超过 256 MB")
    for f in files:
        if Path(f.filename or "").suffix.lower() not in IMAGES or not f.size or f.size > 32 * 1024**2:
            raise HTTPException(422, f"{f.filename} 请使用非空且不超过 32 MB 的 PNG、JPEG 或 WebP 图片")


def save_photo(item, image, cleanup, cfg):
    name = Path(image.filename).name
    suffix = Path(name).suffix.lower()
    try:
        thumb = validate_file(image.file, "S", suffix)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, f"{name} · {exc.detail}") from exc
    ref = str(uuid4())
    folder = media_dir() / "resources" / str(item.id)
    # Direct OSS transfers keep their server-side copy path. Hash those photos
    # only if they are actually published, using the verified destination.
    checksum = None
    if not isinstance(image.file, storage.ObjectReader):
        image.file.seek(0)
        checksum = file_digest(image.file, "sha256").hexdigest()
    original = storage.persist(cfg, folder / (ref + suffix), image.file, cleanup)
    jpeg = storage.jpeg(thumb)
    preview = storage.persist(cfg, folder / (ref + ".thumb.jpg"), jpeg, cleanup)
    return {
        "id": ref,
        "name": name,
        "path": original,
        "checksum": checksum,
        "thumb": preview,
        "size": image.size,
        "thumbSize": jpeg.getbuffer().nbytes,
    }


def codes_for(db, key):
    return {
        c.upper(): rid for c, rid in db.execute(select(Resource.code, Resource.id).where(Resource.project_id == key))
    }


def set_fields(item, data, codes):
    code = (data.code or "").upper()
    if not code:
        prefix = {"人物": "P", "场景": "L", "道具": "D"}[data.kind]
        n = 1
        while f"{prefix}{n:02}" in codes:
            n += 1
        code = f"{prefix}{n:02}"
    if code in codes and codes[code] != item.id:
        raise HTTPException(409, f"编号 {code} 已被使用，归档资产也会保留编号")
    codes[code] = item.id
    item.kind, item.name, item.code = data.kind, data.name, code
    item.description, item.continuity = data.description, data.continuity


@router.post("/projects/{key}/resources", status_code=201)
@router.put("/projects/{key}/resources/{rid}")
def save_resource(
    key: str,
    db: Database,
    image: Annotated[list[UploadFile], File(default_factory=list)],
    metadata: str = Form(...),
    keep_cover: bool = Form(False),
    staged: str = Form(""),
    rid: UUID | None = None,
    revision: int | None = None,
):
    try:
        data = ResourceData.model_validate_json(metadata)
    except ValidationError:
        raise HTTPException(422, "请填写资产名称，编号仅支持字母、数字、下划线和短横线") from None
    image = storage.images(db, key, staged, image)
    check_images(image)
    if rid:
        item = resource_for(db, key, rid, revision)
        if item.archived:
            raise HTTPException(409, "请先恢复该资产")
    else:
        project_for(db, key, True)
        item = Resource(id=uuid4(), project_id=key, photos=[])
    set_fields(item, data, codes_for(db, key))
    db.add(item)
    with storage.media_transaction(db) as cleanup:
        if image:
            cfg = storage.for_project(db, key)
            photos = [save_photo(item, f, cleanup, cfg) for f in image]
            item.photos = item.photos + photos if keep_cover else photos + item.photos
        return {"id": item.id}


@router.post("/projects/{key}/resources/batch", status_code=201)
def batch_resources(
    key: str,
    db: Database,
    image: Annotated[list[UploadFile], File(default_factory=list)],
    metadata: str = Form(...),
    staged: str = Form(""),
):
    project_for(db, key, True)
    image = storage.images(db, key, staged, image)
    check_images(image)
    try:
        entries = TypeAdapter(list[ResourceData]).validate_json(metadata)
    except ValidationError:
        raise HTTPException(422, "请检查每项的名称、类型和编号") from None
    if not image or len(entries) != len(image):
        raise HTTPException(422, "每张图片必须对应一项资产")
    codes = codes_for(db, key)
    items = [Resource(id=uuid4(), project_id=key, photos=[]) for _ in entries]
    # Reserve hand-picked codes before allocating the remaining ones.
    for item, data in sorted(zip(items, entries, strict=True), key=lambda pair: not pair[1].code):
        set_fields(item, data, codes)
    with storage.media_transaction(db) as cleanup:
        cfg = storage.for_project(db, key)
        for item, f in zip(items, image, strict=True):
            item.photos = [save_photo(item, f, cleanup, cfg)]
        db.add_all(items)
        return {"id": items[0].id, "ids": [i.id for i in items]}


@router.put("/projects/{key}/resources/{rid}/archive")
def archive_resource(key: str, rid: UUID, revision: int, archived: bool, db: Database):
    resource_for(db, key, rid, revision).archived = archived
    if archived and db.scalar(
        select(Shot.id)
        .join(Episode, Shot.board_id == Episode.board_id)
        .where(Episode.project_id == key, Shot.input_plan.contains({"items": [{"resource_id": str(rid)}]}))
        .limit(1)
    ):
        raise HTTPException(409, "请先从必需参考清单移除该资产")
    return finish(db, rid)


@router.put("/projects/{key}/resources/{rid}/cover/{photo}")
def set_cover(key: str, rid: UUID, revision: int, photo: UUID, db: Database):
    item = resource_for(db, key, rid, revision)
    if item.archived or not any(im["id"] == str(photo) for im in item.photos):
        raise HTTPException(409, "图片不可用")
    item.photos = sorted(item.photos, key=lambda im: im["id"] != str(photo))
    return finish(db, rid)


@router.get("/resources/{rid}/photos/{photo}", response_class=FileResponse)
def photo_file(rid: UUID, photo: UUID, db: Database, thumb: bool = False):
    r = db.get(Resource, rid)
    img = next((i for i in r.photos if i["id"] == str(photo)), None) if r else None
    if not img:
        raise HTTPException(404, "未找到参考图")
    require(db, r.project_id)
    if response := storage.redirect(img.get("thumb", img["path"]) if thumb else img["path"]):
        return response
    root = media_dir() / "resources" / str(rid)
    if img.get("board"):
        root = Path(db.get(Board, img["board"]).root)
    try:
        path = resolve_asset(root, img.get("thumb", img["path"]) if thumb else img["path"])
    except (OSError, RuntimeError):
        raise HTTPException(404, "参考图源文件不可用") from None
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


class Links(FormData):
    ids: list[UUID]
    confirmed: list[UUID] = Field(default_factory=list)


@router.put("/episodes/{key}/shots/{uid}/resources")
def link_resources(key: str, uid: UUID, revision: int, data: Links, db: Database, shot_revision: int | None = None):
    ids = data.ids
    ep, shot = lock_target(db, key, uid, revision, shot_revision)
    old = {link.resource_id: link for link in db.scalars(select(ShotResource).where(ShotResource.shot_id == uid))}
    added = set(ids) - old.keys()
    available = set(
        db.scalars(
            select(Resource.id)
            .where(Resource.project_id == ep.project_id, ~Resource.archived, Resource.id.in_(added))
            .with_for_update()
        )
    )
    if added != available:
        raise HTTPException(409, "只能关联本项目未归档的资产")
    for rid in set(data.confirmed) & old.keys() & set(ids):
        if old[rid].basis.endswith("待核"):
            old[rid].basis = "画面描述 · 已确认"
    if {UUID(r["resource_id"]) for r in shot.input_plan.get("items", [])} - set(ids):
        raise HTTPException(409, "请先从必需参考清单移除该资产")
    for rid in old.keys() - set(ids):
        db.delete(old[rid])
    for rid in added:
        db.add(ShotResource(resource_id=rid, shot_id=uid, basis="手动关联"))
    activity(db, ep.project_id, "关联资产", uid, code=shot.code)
    return finish(db, uid, revision=ep.revision, shot_revision=shot.revision)


@router.get("/projects/{key}/resources/{rid}/shots")
def resource_targets(key: str, rid: UUID, db: Database):
    project_for(db, key)
    item = db.get(Resource, rid)
    if not item or item.project_id != key:
        raise HTTPException(404, "项目中未找到该资产")
    rows = db.execute(
        select(
            Shot.id,
            Shot.board_id,
            Shot.code,
            Shot.info["场"].as_string(),
            Scene.info["title"].as_string(),
            Shot.info["动作"].as_string(),
            Episode.number,
            Episode.revision,
            Board.subtitle,
            MediaVersion.preview_id,
            ShotResource.basis,
        )
        .select_from(Shot)
        .outerjoin(Scene, (Scene.board_id == Shot.board_id) & (Scene.code == Shot.info["场"].as_string()))
        .join(Episode, Episode.board_id == Shot.board_id)
        .join(Board, Board.id == Shot.board_id)
        .outerjoin(MediaVersion, (MediaVersion.shot_id == Shot.id) & (MediaVersion.slot == "S") & MediaVersion.active)
        .outerjoin(ShotResource, (ShotResource.shot_id == Shot.id) & (ShotResource.resource_id == rid))
        .where(Episode.project_id == key, ~Episode.archived, ~Shot.archived)
        .order_by(Episode.number, Shot.position)
    )
    return [
        {
            "id": uid,
            "board": board,
            "code": code,
            "scene": scene,
            "location": location,
            "action": action,
            "number": number,
            "revision": revision,
            "title": title,
            "poster": poster,
            "basis": basis,
        }
        for uid, board, code, scene, location, action, number, revision, title, poster, basis in rows
    ]


class Changes(FormData):
    add: set[UUID]
    remove: set[UUID]
    revisions: dict[str, int]


@router.put("/projects/{key}/resources/{rid}/shots")
def assign_shots(key: str, rid: UUID, revision: int, data: Changes, db: Database):
    require(db, key, MAKE)
    changed = data.add | data.remove
    if not changed or data.add & data.remove:
        raise HTTPException(422, "请选择要新增或解除关联的分镜")
    # Only lock and update affected episodes. The shot editor uses the same revision.
    for board in sorted(data.revisions):
        ep = lock_episode(db, board, data.revisions[board])
        if ep.project_id != key:
            raise HTTPException(409, "分集不属于当前项目")
    targets = dict(db.execute(select(Shot.id, Shot.board_id).where(Shot.id.in_(changed), ~Shot.archived)).all())
    if set(targets) != changed or set(targets.values()) != set(data.revisions):
        raise HTTPException(409, "分镜已移出或分集不匹配，请刷新后重试")
    item = db.get(Resource, rid, with_for_update=True)
    if not item or item.project_id != key or item.archived or item.revision != revision:
        raise HTTPException(409, "资产已变更或不可用，请刷新后重试")
    existing = {
        link.shot_id: link
        for link in db.scalars(
            select(ShotResource).where(ShotResource.resource_id == rid, ShotResource.shot_id.in_(changed))
        )
    }
    if existing.keys() != data.remove:
        raise HTTPException(409, "分镜关联已变更，请刷新后再操作")
    for shot in db.scalars(select(Shot).where(Shot.id.in_(changed))):
        if shot.id in data.remove and any(row["resource_id"] == str(rid) for row in shot.input_plan.get("items", [])):
            raise HTTPException(409, "请先从必需参考清单移除该资产")
        shot.revision += 1
        activity(db, key, "关联资产", shot.id, code=shot.code)
    for link in existing.values():
        db.delete(link)
    db.add_all(ShotResource(shot_id=uid, resource_id=rid, basis="手动关联") for uid in data.add)
    return finish(db, rid)
