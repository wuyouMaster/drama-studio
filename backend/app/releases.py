"""Project-authorized editorial handoff. A release pins originals, not the live edit."""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import Field
from sqlalchemy import func, select, text

from . import issues
from . import release_files as media
from .access import MAKE, MANAGE, Database, activity, actor, people, require, sign_grants, tell
from .models import Asset, Board, Episode, MediaVersion, Project, Release, ReleaseEvent, ReleaseSource, Shot
from .studio import FormData

router = APIRouter(prefix="/api/v1/projects/{key}/releases")


class Scope(FormData):
    board: str
    audio: Literal["required", "optional", "separate"] = "required"
    base_id: UUID | None = None


class Issue(Scope):
    request_id: UUID
    reason: str = Field("", max_length=500)
    token: str = Field(pattern="^[a-f0-9]{64}$")


class Receipt(FormData):
    digest: str = Field(pattern="^[a-f0-9]{64}$")


class Void(FormData):
    reason: str = Field(min_length=1, max_length=500)


def project(db, key, *, write=False, lock=False):
    require(db, key)
    p = db.get(Project, key, with_for_update={"read": True} if lock else None, populate_existing=True)
    if not p:
        raise HTTPException(404, "项目不存在")
    if write and p.archived:
        raise HTTPException(409, "请先恢复已归档的项目")
    return p


def authorized(db, key):
    return actor(db).admin or key in sign_grants(db, actor(db).id)


def signer(db, key, reason):
    require(db, key, MANAGE)
    if not authorized(db, key):
        raise HTTPException(403, "请由获授权的本项目制片签发或废止")
    if actor(db).admin and not reason:
        raise HTTPException(422, "管理员代办必须说明原因")


def identity(db):
    user = actor(db)
    return f"{user.name} · {user.username}"


def release_for(db, key, rid, *, lock=False):
    require(db, key)
    q = select(Release).where(Release.id == rid, Release.project_id == key)
    if lock:
        q = q.with_for_update()
    item = db.scalar(q)
    if not item:
        raise HTTPException(404, "未找到本项目的签发批次")
    return item


def histories(db, ids):
    grouped = defaultdict(list)
    for e in db.scalars(select(ReleaseEvent).where(ReleaseEvent.release_id.in_(ids)).order_by(ReleaseEvent.id.desc())):
        grouped[e.release_id].append(e)
    return grouped


def audit(db, r, action, reason=""):
    db.add(ReleaseEvent(release_id=r.id, actor_id=actor(db).id, by=identity(db), action=action, reason=reason))
    activity(db, r.project_id, action, r.id, code=r.manifest["code"], reason=reason, manifest_sha256=r.digest)
    db.flush()


def alert(db, r, action, events):
    audience = {e.actor_id for e in events if e.action == "签收交付"} | {r.signer_id}
    recipients = {u.id for u, role in people(db, r.project_id) if u.admin or role in MANAGE or u.id in audience}
    tell(
        db,
        r.project_id,
        recipients,
        f"{r.manifest['code']} · {action}",
        f"/?project={r.project_id}&view=releases&release={r.id}",
    )


def flag_returned(db, project_id, shot_id, version_id):
    # A new working selection does not invalidate a package. An explicit rejection does.
    affected = db.scalars(
        select(Release)
        .join(ReleaseSource)
        .where(ReleaseSource.version_id == version_id, Release.project_id == project_id)
        .order_by(Release.number)
        .with_for_update(of=Release)
    ).all()
    logs = histories(db, [r.id for r in affected])
    for r in affected:
        if any(e.action == "废止交付" for e in logs[r.id]):
            continue
        code = next(row["code"] for row in r.manifest["rows"] if row["shot_id"] == str(shot_id))
        audit(db, r, "签发原片已退回", code)
        alert(db, r, "签发原片已退回", logs[r.id])


def standing(events):
    latest = next((e.action for e in events if e.action in {"原件校验失败", "原件校验通过"}), None)
    voided = any(e.action == "废止交付" for e in events)
    returned = any(e.action == "签发原片已退回" for e in events)
    return voided, returned, latest == "原件校验失败"


def available(events, *, verifying=False):
    voided, returned, failed = standing(events)
    if voided:
        raise HTTPException(409, "该批次已废止，仅保留历史清单")
    if returned:
        raise HTTPException(409, "签发原片已退回，请联系制片重新签发")
    if failed and not verifying:
        raise HTTPException(409, "原件未通过校验，请先重新核验")


def delivery_progress(db, projects):
    # Never silently fall back to an obsolete release if the most recent one is withdrawn.
    rows = db.execute(
        select(Release.id, Release.board_id, Release.count)
        .where(Release.project_id.in_(projects))
        .distinct(Release.board_id)
        .order_by(Release.board_id, Release.number.desc())
    ).all()
    logs = histories(db, [row.id for row in rows])
    return {row.board_id: {"done": 0 if any(standing(logs[row.id])) else row.count, "total": row.count} for row in rows}


def summary(db, r, events):
    voided, returned, failed = standing(events)
    m = r.manifest
    receivers = {e.actor_id for e in events if e.action == "签收交付"}
    return {
        **{k: m[k] for k in ("code", "board", "episode", "title", "signer", "issued", "base_id", "base_code")},
        "id": r.id,
        "count": r.count,
        "digest": r.digest,
        "voided": voided,
        "invalid": failed or returned,
        "received": actor(db).id in receivers,
        "receivers": len(receivers),
    }


@router.get("")
def catalog(key: str, db: Database):
    p = project(db, key)
    rows = db.execute(
        select(Episode, Board.subtitle)
        .join(Board)
        .where(Episode.project_id == key, ~Episode.archived)
        .order_by(Episode.number)
    )
    counts = dict(
        db.execute(
            select(Shot.board_id, func.count())
            .join(Episode, Episode.board_id == Shot.board_id)
            .where(Episode.project_id == key, Shot.required, ~Shot.archived)
            .group_by(Shot.board_id)
        ).all()
    )
    items = db.scalars(select(Release).where(Release.project_id == key).order_by(Release.number.desc())).all()
    logs = histories(db, [r.id for r in items])
    return {
        "title": p.title,
        "archived": p.archived,
        "admin": actor(db).admin,
        "can_sign": authorized(db, key),
        "can_receive": actor(db).admin or require(db, key) in MAKE,
        "episodes": [
            {"board": e.board_id, "number": e.number, "title": title, "required": counts.get(e.board_id, 0)}
            for e, title in rows
        ],
        "releases": [summary(db, r, logs[r.id]) for r in items],
    }


def prepare(db, key, scope, cache, *, lock=False):
    """Recompute the scope under the same episode/shot locks as adoption and issue edits."""
    query = (
        select(Episode, Board.subtitle, Board.settings)
        .join(Board)
        .where(Episode.project_id == key, Episode.board_id == scope.board, ~Episode.archived)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update(of=Episode)
    record = db.execute(query).one_or_none()
    if not record:
        raise HTTPException(404, "未找到本项目的有效分集")
    ep, title, settings = record
    p = project(db, key, write=True, lock=lock)
    base = None
    if scope.base_id:
        base = release_for(db, key, scope.base_id, lock=lock)
        if base.board_id != ep.board_id:
            raise HTTPException(409, "差量基准必须属于同一集")
        available(histories(db, [base.id])[base.id])
        if media.digest(base.manifest) != base.digest:
            raise HTTPException(409, "签发清单摘要不一致")
    selected = (
        select(Shot)
        .where(Shot.board_id == ep.board_id, ~Shot.archived)
        .order_by(Shot.position, Shot.id)
        .execution_options(populate_existing=True)
    )
    if lock:
        selected = selected.with_for_update(read=True)
    shots = [s for s in db.scalars(selected) if s.required]
    ids = [s.id for s in shots]
    blocked = issues.blocked_shots(db, ids)
    versions = {
        (v.shot_id, v.slot): (v, a, root)
        for v, a, root in db.execute(
            select(MediaVersion, Asset, Board.root)
            .join(Asset, MediaVersion.asset_id == Asset.id)
            .join(Board, Board.id == Asset.board_id)
            .where(
                MediaVersion.shot_id.in_(ids),
                MediaVersion.active,
                MediaVersion.slot.in_(media.SLOTS),
                Board.project_id == key,
            )
            .execution_options(populate_existing=True)
        )
    }
    sequence = (db.scalar(select(func.max(Release.number)).where(Release.project_id == key)) or 0) + 1
    fps = int(settings.get("fps", 24))
    rows = []
    timeline = 0
    for order, shot in enumerate(shots, 1):
        frames = shot.info["净帧"]
        errors = []
        row = {
            "shot_id": str(shot.id),
            "code": shot.code,
            "scene": shot.info["场"],
            "order": order,
            "fps": fps,
            "frames": frames,
            "in_frame": 0,
            "out_exclusive": frames,
            "timeline_in": timeline,
            "timeline_out_exclusive": timeline + frames,
            "video": None,
            "audio": None,
            "errors": errors,
        }
        timeline += frames
        if shot.id in blocked:
            errors.append("仍有未复核的阻塞问题")
        if not shot.input_plan.get("waiver"):
            inputs = shot.input_plan.get("items", [])
            if any(i.get("pending") for i in inputs):
                errors.append("参考换版待复核")
            if any(not i.get("selected") for i in inputs):
                errors.append("缺少必需参考图")
        for slot in media.SLOTS:
            source = versions.get((shot.id, slot))
            if not source:
                if slot == "video":
                    errors.append("缺少已通过并采用的视频")
                continue
            v, asset, root = source
            if slot == "video" and (v.review != "已通过" or v.input_check):
                errors.append("视频未通过审核或输入待核对")
            k = (asset.id, asset.path, root, asset.checksum, asset.byte_size, asset.retired, slot)
            if k not in cache:
                if lock:
                    raise HTTPException(409, "签发范围已变化，请重新预检")
                try:
                    cache[k] = media.inspect_original(asset, root, slot == "video")
                except media.UNREADABLE:
                    cache[k] = None
            if not cache[k]:
                errors.append("视频原件校验失败" if slot == "video" else "音频原件校验失败")
                continue
            info = cache[k]
            row[slot] = {
                **info,
                "number": v.number,
                "version_id": str(v.id),
                "filename": f"{slot}-{asset.id}.{info['format']}",
            }
        media.check_row(row, scope.audio)
        rows.append(row)
    delta = media.delta(rows, base.manifest["rows"] if base else [])
    result = {
        "code": f"D{sequence:03d}",
        "project_id": key,
        "project_title": p.title,
        "board": ep.board_id,
        "episode": ep.number,
        "title": title,
        "revision": ep.revision,
        "fps": fps,
        "audio": scope.audio,
        "rows": rows,
        "delta": delta,
        "base_id": str(base.id) if base else None,
        "base_code": base.manifest["code"] if base else None,
        "base_digest": base.digest if base else None,
        "errors": [] if shots else ["请先选择本集必交镜头"],
    }
    result["token"] = media.digest([result, [(str(s.id), s.revision) for s in shots]])
    return result


@router.post("/preview")
def preview(key: str, data: Scope, db: Database):
    project(db, key, write=True)
    return prepare(db, key, data, {})


def replay(db, key, data):
    old = db.scalar(
        select(Release).where(
            Release.project_id == key, Release.signer_id == actor(db).id, Release.request_id == data.request_id
        )
    )
    if old and old.fingerprint != media.digest(data.model_dump(mode="json")):
        raise HTTPException(409, "签发请求编号已用于其他清单")
    return old


@router.post("")
def issue(key: str, data: Issue, db: Database):
    project(db, key, write=True)
    signer(db, key, data.reason)
    if old := replay(db, key, data):
        return summary(db, old, histories(db, [old.id])[old.id])
    cache = {}
    # Hash each unique original once per signing attempt, outside the editing locks.
    preflight = prepare(db, key, data, cache)
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:name,0))"), {"name": "release:" + key})
    if old := replay(db, key, data):
        return summary(db, old, histories(db, [old.id])[old.id])
    if preflight["token"] != data.token:
        raise HTTPException(409, "签发范围已变化，请重新预检")
    prepared = prepare(db, key, data, cache, lock=True)
    if prepared.pop("token") != data.token:
        raise HTTPException(409, "签发范围已变化，请重新预检")
    if prepared["errors"] or any(r["errors"] for r in prepared["rows"]):
        raise HTTPException(409, "请补齐预检清单中的缺件后再签发")
    uid = uuid4()
    manifest = {
        **prepared,
        "id": str(uid),
        "schema": 1,
        "issued": datetime.now(UTC).isoformat(),
        "signer_id": str(actor(db).id),
        "signer": identity(db),
        "reason": data.reason,
        "emergency": actor(db).admin,
    }
    r = Release(
        id=uid,
        project_id=key,
        board_id=data.board,
        number=int(manifest["code"][1:]),
        signer_id=actor(db).id,
        request_id=data.request_id,
        fingerprint=media.digest(data.model_dump(mode="json")),
        digest=media.digest(manifest),
        manifest=manifest,
        count=len(manifest["rows"]),
    )
    db.add(r)
    db.flush()
    db.add_all(
        ReleaseSource(release_id=r.id, version_id=UUID(f["version_id"]), asset_id=UUID(f["asset_id"]))
        for _, _, f in media.files(manifest["rows"])
    )
    audit(db, r, "签发交付", data.reason)
    recipients = {u.id for u, role in people(db, key) if role in MAKE or u.admin}
    tell(db, key, recipients, f"{manifest['code']} · 已签发", f"/?project={key}&view=releases&release={uid}")
    result = summary(db, r, [])
    db.commit()
    return result


@router.get("/{rid}")
def details(key: str, rid: UUID, db: Database):
    r = release_for(db, key, rid)
    logs = histories(db, [rid])[rid]
    _, returned, failed = standing(logs)
    warnings = []
    if returned:
        warnings.append("签发原片已退回，请联系制片重新签发")
    if failed:
        warnings.append("原件未通过校验，请先重新核验")
    if issues.blocked_shots(db, (UUID(row["shot_id"]) for row in r.manifest["rows"])):
        warnings.append("工作区仍有未复核的问题，签发清单保持原样")
    events = [{"action": e.action, "by": e.by, "created": e.created, "reason": e.reason} for e in logs]
    return {
        **r.manifest,
        **summary(db, r, logs),
        "receipts": [e for e in events if e["action"] == "签收交付"],
        "events": events,
        "warnings": warnings,
    }


def check(db, r, events):
    errors = media.verify_files(db, r)
    action = "原件校验失败" if errors else "原件校验通过"
    audit(db, r, action)
    if errors and not standing(events)[2]:
        alert(db, r, action, events)
    return errors


@router.post("/{rid}/verify")
def verify(key: str, rid: UUID, db: Database):
    require(db, key, MAKE)
    project(db, key, write=True, lock=True)
    r = release_for(db, key, rid, lock=True)
    logs = histories(db, [rid])[rid]
    available(logs, verifying=True)
    errors = check(db, r, logs)
    db.commit()
    return {"ok": not errors, "errors": errors}


@router.post("/{rid}/receive")
def receive(key: str, rid: UUID, data: Receipt, db: Database):
    require(db, key, MAKE)
    project(db, key, write=True, lock=True)
    r = release_for(db, key, rid, lock=True)
    logs = histories(db, [rid])[rid]
    available(logs, verifying=True)
    if r.digest != data.digest:
        raise HTTPException(409, "签发清单摘要不一致")
    if check(db, r, logs):
        db.commit()
        raise HTTPException(409, "原件未通过校验，请先重新核验")
    if not any(e.action == "签收交付" and e.actor_id == actor(db).id for e in logs):
        audit(db, r, "签收交付")
        tell(db, key, [r.signer_id], f"{r.manifest['code']} · 签收交付", f"/?project={key}&view=releases&release={rid}")
    result = summary(db, r, histories(db, [rid])[rid])
    db.commit()
    return result


@router.post("/{rid}/void")
def void(key: str, rid: UUID, data: Void, db: Database):
    project(db, key, write=True, lock=True)
    signer(db, key, data.reason)
    r = release_for(db, key, rid, lock=True)
    logs = histories(db, [rid])[rid]
    if not standing(logs)[0]:
        audit(db, r, "废止交付", data.reason)
        alert(db, r, "废止交付", logs)
    result = summary(db, r, histories(db, [rid])[rid])
    db.commit()
    return result


@router.get("/{rid}/manifest.{fmt}")
def manifest(key: str, rid: UUID, fmt: Literal["csv", "json"], db: Database):
    r = release_for(db, key, rid)
    if media.digest(r.manifest) != r.digest:
        raise HTTPException(409, "签发清单摘要不一致")
    body = media.encoded(r.manifest) if fmt == "json" else media.csv_manifest(r.manifest)
    return Response(
        body,
        media_type="application/json" if fmt == "json" else "text/csv",
        headers={"Content-Disposition": f'attachment; filename="D{r.number:03d}.{fmt}"'},
    )


@router.get("/{rid}/files/{aid}")
def file(key: str, rid: UUID, aid: UUID, db: Database):
    r = release_for(db, key, rid)
    available(histories(db, [rid])[rid])
    return media.download(db, r, asset_id=aid)


@router.get("/{rid}/package.zip")
def package(key: str, rid: UUID, db: Database, delta: bool = False):
    r = release_for(db, key, rid)
    available(histories(db, [rid])[rid])
    return media.download(db, r, changes_only=delta)
