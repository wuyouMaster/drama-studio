"""Required production references and the exact published photos chosen per shot.

A regular ShotResource is only a candidate. input_plan is keyed by stable resource
IDs and contains the immutable photo metadata used by a shot. Never reconstruct
past deliveries by reading today's resource cover.
"""

from collections import defaultdict
from datetime import UTC, datetime
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import select

from . import storage
from .access import ADMIN, MAKE, MANAGE, Database, activity, actor, require, roster, tell
from .episodes import media_dir
from .library import resolve_asset
from .models import Account, Board, Episode, Project, Resource, Shot, ShotResource, Task
from .origins import flag_pending, snapshot
from .studio import FormData, finish, guard, lock_target
from .tasks import lock_plan

router = APIRouter(prefix="/api/v1/projects/{key}/inputs")


class Requirement(FormData):
    resource_id: UUID
    owner_id: UUID
    photo_id: UUID | None = None


class Plan(FormData):
    shot_revision: int = Field(ge=1)
    mode: Literal["必需", "免资产", "未核对"]
    items: list[Requirement] = Field(default_factory=list, max_length=100)


class Decision(FormData):
    shot_revision: int = Field(ge=1)
    revision: int = Field(ge=1)
    resource_id: UUID
    action: Literal["保留", "改用"]


class Waiver(FormData):
    shot_revision: int = Field(ge=1)
    reason: str | None = Field(min_length=1, max_length=500)


class Preview(FormData):
    revision: int = Field(ge=1)
    photo_id: UUID


class Publish(Preview):
    token: str = Field(min_length=64, max_length=64)


def references(shot):
    """Return copies so later decisions cannot mutate a delivery's input snapshot."""
    return [dict(row["selected"]) for row in (shot.input_plan or {}).get("items", []) if row.get("selected")]


def _set_plan(db, shot, plan):
    before = snapshot(shot)
    shot.input_plan = plan
    flag_pending(db, shot, before)


def _state(plan, members):
    rows = plan.get("items", [])
    pending = any(r.get("pending") for r in rows)
    missing = [
        f"{row['name']} · {members.get(row['owner_id'], '待接手')}"
        for row in rows
        if not row.get("selected") or row.get("pending")
    ]
    status = "未核对"
    if plan.get("mode") == "免资产":
        status = "免资产"
    elif rows:
        status = "待复核" if pending else "缺参考" if missing else "已就绪"
    if plan.get("waiver"):
        status = "已豁免"
    return {
        "status": status,
        "ready": status in {"免资产", "已就绪", "已豁免"},
        "total": len(rows),
        "done": len(rows) - len(missing),
        "missing": missing,
    }


def _members(db, key):
    return {str(m["id"]): m["name"] for m in roster(db, key) if m["role"] in MAKE | {ADMIN}}


def _active(key):
    return (Episode.project_id == key, ~Episode.archived, ~Shot.archived)


def readiness(db, project_id, shot_ids=None):
    query = (
        select(Shot.id, Shot.input_plan).join(Episode, Shot.board_id == Episode.board_id).where(*_active(project_id))
    )
    if shot_ids is not None:
        query = query.where(Shot.id.in_(shot_ids))
    members = _members(db, project_id)
    return {sid: _state(plan or {}, members) for sid, plan in db.execute(query)}


def _project(db, key, roles=None):
    role = require(db, key, roles)
    if roles:
        lock_plan(db, key)
    project = db.get(Project, key)
    if not project:
        raise HTTPException(404, "项目不存在")
    return project, role


def _resource(db, key, rid, lock=False):
    item = db.get(Resource, rid, with_for_update=lock, populate_existing=lock)
    if not item or item.project_id != key or item.archived:
        raise HTTPException(404, "未找到本项目可用资产")
    return item


def _target(db, key, uid, revision, roles):
    board = db.scalar(
        select(Shot.board_id).join(Episode, Shot.board_id == Episode.board_id).where(Shot.id == uid, *_active(key))
    )
    if not board:
        raise HTTPException(404, "未找到可用镜头")
    return lock_target(db, board, uid, None, revision, roles)


def _photo(item, pid):
    img = next((img for img in item.photos if img["id"] == str(pid)), None)
    if not img:
        raise HTTPException(422, "参考图片与资产不匹配")
    return img


def _checksum(db, item, photo):
    if photo.get("checksum"):
        return photo["checksum"]
    try:
        with photo_stream(db, item, photo) as source:
            return file_digest(source, "sha256").hexdigest()
    except (OSError, RuntimeError):
        raise HTTPException(409, "无法核验参考图原件，请确认源文件仍可读取") from None


def photo_stream(db, item, photo):
    try:
        if photo["path"].startswith("oss://"):
            region, bucket, key = photo["path"][6:].split("/", 2)
            cfg = (
                storage.settings()
                .model_copy(update={"mode": "oss", "region": region, "bucket": bucket, "cdn": False})
                .check()
            )
            source = storage.ObjectReader(cfg, key, photo["size"], keep=True)
        else:
            root = (
                Path(db.get(Board, photo["board"]).root)
                if photo.get("board")
                else media_dir() / "resources" / str(item.id)
            )
            source = resolve_asset(root, photo["path"]).open("rb")
        return source
    except (OSError, KeyError, ValueError, RuntimeError):
        raise HTTPException(409, "无法核验参考图原件，请确认源文件仍可读取") from None


def _selection(item, pid):
    if not item.published_photo or item.published_photo != str(pid):
        raise HTTPException(409, "请选择该资产当前发布的参考图")
    img = _photo(item, pid)
    return {
        "resource_id": str(item.id),
        "name": item.name,
        "kind": item.kind,
        "photo_id": img["id"],
        "number": item.publish_number,
        "checksum": img["checksum"],
    }


def _notify(db, key, shot, action, extra=()):
    owners = db.scalars(
        select(Task.owner_id).where(
            Task.project_id == key, Task.shot_id == shot.id, Task.status.not_in(["已取消", "已完成"])
        )
    )
    current = {m["id"] for m in roster(db, key) if m["role"] in MAKE | {ADMIN}}
    tell(
        db,
        key,
        (set(owners) | set(extra)) & current,
        f"{shot.code} · {action}",
        f"/?project={key}&view=inputs&shot={shot.id}",
    )


@router.get("")
def overview(key: str, db: Database):
    project, _ = _project(db, key)
    members = [m for m in roster(db, key) if m["role"] in MAKE | {ADMIN}]
    names = {str(m["id"]): m["name"] for m in members}
    linked = defaultdict(list)
    for sid, rid in db.execute(
        select(ShotResource.shot_id, ShotResource.resource_id)
        .join(Shot)
        .join(Episode, Shot.board_id == Episode.board_id)
        .where(*_active(key))
    ):
        linked[sid].append(rid)
    shots = []
    for shot, number in db.execute(
        select(Shot, Episode.number)
        .join(Episode, Shot.board_id == Episode.board_id)
        .where(*_active(key))
        .order_by(Episode.number, Shot.position)
    ):
        plan = shot.input_plan or {}
        shots.append(
            dict(
                id=shot.id,
                code=shot.code,
                number=number,
                board=shot.board_id,
                shot_revision=shot.revision,
                action=shot.info.get("动作", "")[:120],
                linked=linked[shot.id],
                mode=plan.get("mode", "未核对"),
                items=plan.get("items", []),
                waiver=plan.get("waiver"),
                **_state(plan, names),
            )
        )
    resources = [
        {
            "id": r.id,
            "code": r.code,
            "name": r.name,
            "kind": r.kind,
            "revision": r.revision,
            "published_photo": r.published_photo,
            "publish_number": r.publish_number,
            "photos": [{"id": p["id"], "name": p["name"]} for p in r.photos],
        }
        for r in db.scalars(
            select(Resource).where(Resource.project_id == key, ~Resource.archived).order_by(Resource.code)
        )
    ]
    return {
        "title": project.title,
        "archived": project.archived,
        "members": members,
        "shots": shots,
        "resources": resources,
    }


@router.put("/shots/{uid}")
def plan(key: str, uid: UUID, data: Plan, db: Database):
    _project(db, key, MANAGE)
    ids = {row.resource_id for row in data.items}
    if (data.mode == "必需") != bool(ids) or len(ids) != len(data.items):
        raise HTTPException(422, "必需清单至少包含一项资产，同一资产只能选一次")
    owners = {r.owner_id for r in data.items}
    if owners:
        list(
            db.scalars(select(Account.id).where(Account.id.in_(owners)).order_by(Account.id).with_for_update(read=True))
        )
        if {str(o) for o in owners} - _members(db, key).keys():
            raise HTTPException(422, "请选择本项目的制作或制片成员")
    _, shot = _target(db, key, uid, data.shot_revision, MANAGE)
    previous = {r["resource_id"]: r for r in (shot.input_plan or {}).get("items", [])}
    resources = {
        r.id: r
        for r in db.scalars(
            select(Resource)
            .where(Resource.project_id == key, Resource.id.in_(ids), ~Resource.archived)
            .order_by(Resource.id)
            .with_for_update(read=True)
        )
    }
    if ids != resources.keys():
        raise HTTPException(422, "必需清单包含不可用或其他项目的资产")
    rows = []
    for row in data.items:
        item = resources[row.resource_id]
        old = previous.get(str(item.id), {})
        prior = old.get("selected")
        kept = prior and str(row.photo_id) == prior["photo_id"]
        selected = prior if kept else _selection(item, row.photo_id) if row.photo_id else None
        rows.append(
            {
                "resource_id": str(item.id),
                "name": item.name,
                "owner_id": str(row.owner_id),
                "selected": selected,
                "pending": bool(kept and old["pending"]),
            }
        )
    existing = set(db.scalars(select(ShotResource.resource_id).where(ShotResource.shot_id == uid)))
    db.add_all(ShotResource(shot_id=uid, resource_id=rid, basis="必需参考") for rid in ids - existing)
    _set_plan(db, shot, {"mode": data.mode, "items": rows})
    activity(db, key, "配置参考", uid, code=shot.code, mode=data.mode, items=rows)
    _notify(db, key, shot, "配置参考", owners)
    return finish(db, uid, shot_revision=shot.revision)


@router.post("/shots/{uid}/waiver")
def waive(key: str, uid: UUID, data: Waiver, db: Database):
    _project(db, key, MANAGE)
    _, shot = _target(db, key, uid, data.shot_revision, MANAGE)
    plan = dict(shot.input_plan or {})
    if data.reason:
        if _state(plan, {})["ready"]:
            raise HTTPException(409, "该镜已就绪或已豁免")
        user = actor(db)
        plan["waiver"] = {
            "reason": data.reason,
            "by": f"{user.name} · {user.username}",
            "actor_id": str(user.id),
            "created": datetime.now(UTC).isoformat(),
        }
        action = "豁免参考"
    else:
        if not plan.pop("waiver", None):
            raise HTTPException(409, "该镜没有可撤销的豁免")
        action = "撤销豁免"
    _set_plan(db, shot, plan)
    activity(db, key, action, uid, code=shot.code, reason=data.reason)
    _notify(db, key, shot, action)
    return finish(db, uid, shot_revision=shot.revision)


@router.post("/shots/{uid}/choices")
def choose(key: str, uid: UUID, data: Decision, db: Database):
    _, role = _project(db, key, MAKE)
    _, shot = _target(db, key, uid, data.shot_revision, MAKE)
    item = _resource(db, key, data.resource_id, lock=True)
    if item.revision != data.revision:
        raise HTTPException(409, "参考已更新，请刷新后核对")
    rows = [dict(row) for row in shot.input_plan.get("items", [])]
    row = next((r for r in rows if r["resource_id"] == str(item.id)), None)
    if not row:
        raise HTTPException(404, "该资产不在本镜必需清单中")
    if role not in {ADMIN, "制片"} and str(actor(db).id) != row["owner_id"]:
        raise HTTPException(403, "请由参考负责人或制片核对")
    if data.action == "保留":
        if not row["selected"] or not row["pending"]:
            raise HTTPException(409, "该参考无需复核")
        action = "保留参考"
    else:
        if row["selected"] and row["selected"]["number"] == item.publish_number:
            raise HTTPException(409, "该镜已使用当前发布版")
        row["selected"] = _selection(item, item.published_photo)
        action = "选用参考"
    row["pending"] = False
    _set_plan(db, shot, {"mode": "必需", "items": rows})
    activity(db, key, action, uid, code=shot.code, **row["selected"])
    _notify(db, key, shot, action, [UUID(row["owner_id"])])
    return finish(db, uid, shot_revision=shot.revision)


def _impacted(db, key, item):
    if not item.published_photo:
        return []
    usage = {"items": [{"resource_id": str(item.id), "selected": {"number": item.publish_number}}]}
    return list(
        db.execute(
            select(Shot.id, Shot.board_id, Shot.code, Episode.number, Shot.revision)
            .join(Episode, Shot.board_id == Episode.board_id)
            .where(*_active(key), Shot.input_plan.contains(usage))
            .order_by(Episode.number, Shot.position)
        )
    )


def _preview(item, data, affected):
    if data.revision != item.revision:
        raise HTTPException(409, "参考已更新，请刷新后核对")
    img = _photo(item, data.photo_id)
    if item.published_photo == img["id"]:
        raise HTTPException(409, "该图片已经发布")
    token = sha256(f"{item.id}/{item.revision}/{img['id']}/{affected}".encode()).hexdigest()
    return {
        "token": token,
        "number": item.publish_number + 1,
        "shots": [{"id": s.id, "code": s.code, "number": s.number} for s in affected],
    }


@router.post("/resources/{rid}/preview")
def preview(key: str, rid: UUID, data: Preview, db: Database):
    require(db, key, MAKE)
    item = _resource(db, key, rid)
    return _preview(item, data, _impacted(db, key, item))


@router.post("/resources/{rid}/publish")
def publish(key: str, rid: UUID, data: Publish, db: Database):
    _project(db, key, MAKE)
    item = _resource(db, key, rid)
    planned = _impacted(db, key, item)
    if _preview(item, data, planned)["token"] != data.token:
        raise HTTPException(409, "受影响镜头有变化，请重新预览")
    boards = {row.board_id for row in planned}
    episodes = {
        e.board_id: e
        for e in db.scalars(
            select(Episode).where(Episode.board_id.in_(boards)).order_by(Episode.board_id).with_for_update()
        )
    }
    item = _resource(db, key, rid, lock=True)
    affected = _impacted(db, key, item)
    if _preview(item, data, affected)["token"] != data.token:
        raise HTTPException(409, "受影响镜头有变化，请重新预览")
    img = _photo(item, data.photo_id)
    checksum = _checksum(db, item, img)
    item.photos = [{**p, "checksum": checksum} if p["id"] == img["id"] else p for p in item.photos]
    guard(item, data.revision)
    item.published_photo = img["id"]
    item.publish_number += 1
    for ep in episodes.values():
        ep.revision += 1
    changed = {s.id for s in affected}
    active_owners = defaultdict(set)
    for sid, owner in db.execute(
        select(Task.shot_id, Task.owner_id).where(
            Task.project_id == key, Task.shot_id.in_(changed), Task.status.not_in(["已取消", "已完成"])
        )
    ):
        active_owners[sid].add(owner)
    current = {m["id"] for m in roster(db, key) if m["role"] in MAKE | {ADMIN}}
    for shot in db.scalars(select(Shot).where(Shot.id.in_(changed)).order_by(Shot.id).with_for_update()):
        rows = [dict(r) for r in shot.input_plan["items"]]
        row = next(r for r in rows if r["resource_id"] == str(rid))
        row["pending"] = True
        _set_plan(db, shot, {"mode": "必需", "items": rows})
        shot.revision += 1
        active_owners[shot.id].add(UUID(row["owner_id"]))
        activity(db, key, "参考待复核", shot.id, code=shot.code, resource_id=str(rid), number=item.publish_number)
        tell(
            db,
            key,
            active_owners[shot.id] & current,
            f"{shot.code} · 参考待复核",
            f"/?project={key}&view=inputs&shot={shot.id}",
        )
    activity(
        db,
        key,
        "发布参考",
        rid,
        name=item.name,
        number=item.publish_number,
        photo_id=img["id"],
        checksum=checksum,
        affected=sorted(map(str, changed)),
    )
    return finish(db, rid, number=item.publish_number, revision=item.revision, affected=len(changed))
