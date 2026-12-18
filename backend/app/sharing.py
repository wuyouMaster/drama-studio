"""A recipient gets a fixed list of selected inputs, never project membership."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field, SecretStr
from sqlalchemy import select

from . import issues, releases, tasks
from .access import MANAGE, Database, Raw, activity, actor, require
from .feedback import check_time, note_target
from .ink import Drawing
from .inputs import references
from .models import (
    Account,
    Episode,
    ExternalNote,
    ExternalShare,
    MediaVersion,
    Notice,
    Resource,
    ReviewEvent,
    ReviewIssue,
    Shot,
    Task,
)
from .origins import snapshot
from .share_access import COOKIE, enabled, guest, issue_token, missing, retire, selected, session_code, status
from .studio import FormData

router = APIRouter(prefix="/api/v1")
BASE = "/projects/{key}/shares"
LINK = BASE + "/{uid}"
GUEST = "/guest/{uid}"
ITEM = GUEST + "/items/{item}"


class Recipient(FormData):
    recipient: str = Field(min_length=1, max_length=80)
    days: int = Field(default=7, ge=1, le=30)


class WorkItem(FormData):
    id: UUID
    revision: int = Field(ge=1)
    refs: list[UUID] = Field(default_factory=list, max_length=100)


class Publish(Recipient):
    kind: Literal["client", "vendor"]
    title: str = Field(min_length=1, max_length=100)
    brief: str = Field(default="", max_length=2000)
    comment: bool = False
    download: bool = False
    versions: list[UUID] = Field(default_factory=list, max_length=50)
    tasks: list[WorkItem] = Field(default_factory=list, max_length=30)


class Reason(FormData):
    reason: str = Field(min_length=1, max_length=300)


class Reassign(Reason, Recipient):
    pass


class Convert(FormData):
    message: str = Field(min_length=1, max_length=2000)
    blocking: bool = False


class Invite(FormData):
    token: SecretStr


class Comment(FormData):
    request_id: UUID
    message: str = Field(min_length=1, max_length=2000)
    time_ms: int | None = Field(default=None, ge=0, le=2147483647)
    drawing: Drawing | None = None


def levels(v):
    return [
        r
        for r in v.renditions
        if r.get("bandwidth") and min(r["width"], r["height"]) <= 720 and r["asset"] != str(v.asset_id)
    ]


def ready(v):
    return bool(v.preview_id and v.preview_id != v.asset_id and levels(v) and v.processing == "已完成")


def task_rows(key):
    return (
        select(Task, Shot, Episode.number, Account.name)
        .join(Shot, Shot.id == Task.shot_id)
        .join(Episode, Episode.board_id == Shot.board_id)
        .join(Account, Account.id == Task.owner_id)
        .where(
            Task.project_id == key,
            Episode.project_id == key,
            Task.board_id == Shot.board_id,
            ~Episode.archived,
            ~Shot.archived,
            Account.enabled,
            # A returned shot accepts a replacement through its rework task only.
            Task.version_id.is_not(None)
            | ~select(MediaVersion.id)
            .where(
                MediaVersion.shot_id == Shot.id,
                MediaVersion.slot == "video",
                MediaVersion.review.in_(["待返工", "返工中"]),
            )
            .exists(),
            Task.status.in_(["待开始", "进行中"]),
            (Task.stage == "视频") | (Task.requirement == "视频") | Task.version_id.is_not(None),
        )
        .order_by(Episode.number, Shot.position, Task.id)
    )


def video_rows(key):
    return (
        select(MediaVersion, Shot, Episode.number)
        .join(Shot, Shot.id == MediaVersion.shot_id)
        .join(Episode, Episode.board_id == Shot.board_id)
        .where(Episode.project_id == key, ~Episode.archived, ~Shot.archived, MediaVersion.slot == "video")
        .order_by(Episode.number, Shot.position, MediaVersion.number.desc())
    )


def projection(share, notes, *, internal=False):
    # Whitelists are intentional. Internal IDs, media paths, task history, inputs
    # and the producer's subsequent edits are never sent to the recipient.
    result = {
        k: getattr(share, k) for k in ("id", "kind", "recipient", "title", "brief", "expires", "comment", "download")
    }
    items = []
    for row in share.items:
        item = {
            k: row[k]
            for k in ("id", "code", "episode", "number", "title", "due", "delivered", "duration_ms")
            if k in row
        }
        if share.kind == "vendor":
            item["refs"] = [{"id": r["id"], "name": r["name"]} for r in row["refs"]]
        if internal:
            item.update(shot_id=row["shot_id"], version_id=row.get("version_id"), asset_id=row.get("asset_id"))
        items.append(item)
    result["items"] = items
    result["notes"] = [
        {
            k: getattr(n, k)
            for k in ("id", "item", "message", "time_ms", "created", "drawing", *(["event_id"] if internal else []))
        }
        for n in notes
    ]
    if internal:
        result.update(created=share.created, by=share.by, reason=share.reason)
    return result


@router.get(BASE)
def dashboard(key: str, db: Database):
    require(db, key, MANAGE)
    project = releases.project(db, key)
    shares = []
    busy = set()
    notes = defaultdict(list)
    for n in db.scalars(
        select(ExternalNote).join(ExternalShare).where(ExternalShare.project_id == key).order_by(ExternalNote.created)
    ):
        notes[n.share_id].append(n)
    for s in db.scalars(
        select(ExternalShare).where(ExternalShare.project_id == key).order_by(ExternalShare.created.desc())
    ):
        state = status(db, s)
        shares.append({**projection(s, notes[s.id], internal=True), "status": state})
        if state == "active" and s.kind == "vendor":
            busy.update(i["task"] for i in s.items)
    can_publish = releases.authorized(db, key)
    videos = (
        [
            {"id": v.id, "episode": ep, "code": shot.code, "number": v.number, "ready": ready(v), "review": v.review}
            for v, shot, ep in db.execute(video_rows(key))
        ]
        if can_publish
        else []
    )
    jobs = [
        {
            "id": t.id,
            "episode": ep,
            "code": s.code,
            "title": t.title,
            "revision": t.revision,
            "status": t.status,
            "owner": owner,
            "refs": [{"id": r["photo_id"], "name": r["name"]} for r in references(s)],
        }
        for t, s, ep, owner in db.execute(task_rows(key))
        if str(t.id) not in busy
    ]
    return {
        "title": project.title,
        "archived": project.archived,
        "enabled": enabled(),
        "can_publish": can_publish,
        "shares": shares,
        "videos": videos,
        "tasks": jobs,
    }


def target(db, key, uid, *, lock=True):
    require(db, key, MANAGE)
    s = db.get(ExternalShare, uid, with_for_update=lock, populate_existing=True)
    if not s or s.project_id != key:
        raise missing()
    return s


def client_items(db, key, versions):
    if not releases.authorized(db, key):
        raise HTTPException(403, "仅签发人可发布客户审片单")
    query = (
        video_rows(key)
        .where(MediaVersion.id.in_(versions))
        .with_for_update(read=True, of=[Shot, Episode, MediaVersion])
    )
    rows = {v.id: (v, shot, ep) for v, shot, ep in db.execute(query)}
    if len(rows) != len(versions):
        raise HTTPException(422, "请选择本项目不同的视频版本")
    items = []
    for vid in versions:
        v, shot, ep = rows[vid]
        if not ready(v):
            raise HTTPException(409, "请先生成播放副本")
        items.append(
            {
                "id": str(uuid4()),
                "code": shot.code,
                "episode": ep,
                "number": v.number,
                "version_id": str(v.id),
                "asset_id": str(v.asset_id),
                "duration_ms": v.duration_ms,
                "shot_id": str(shot.id),
                "levels": levels(v),
                "cover": str(v.preview_id),
            }
        )
    return items


def vendor_items(db, key, choices):
    tasks.lock_plan(db, key)
    ids = [c.id for c in choices]
    q = task_rows(key).where(Task.id.in_(ids)).with_for_update(read=True, of=[Shot, Episode, Task, Account])
    rows = {t.id: (t, shot, ep) for t, shot, ep, _ in db.execute(q)}
    if len(rows) != len(ids):
        raise HTTPException(422, "请选择本项目不同的有效视频任务")
    current = select(ExternalShare).where(
        ExternalShare.project_id == key,
        ExternalShare.kind == "vendor",
        ExternalShare.revoked.is_(None),
        ExternalShare.expires > datetime.now(UTC),
    )
    for other in db.scalars(current):
        if any(UUID(row["task"]) in rows for row in other.items) and status(db, other) == "active":
            raise HTTPException(409, "任务已在有效的外包任务包中")
    items = []
    for choice in choices:
        t, shot, ep = rows[choice.id]
        if choice.revision != t.revision:
            raise HTTPException(409, "任务已更新，请刷新后重试")
        tasks.ensure_ready(db, t)
        inputs = snapshot(shot, t.id)
        chosen = {str(ref) for ref in choice.refs}
        refs = []
        for r in inputs["references"]:
            if r["photo_id"] not in chosen:
                continue
            resource = db.get(Resource, UUID(r["resource_id"]))
            if not resource or resource.project_id != key or resource.archived:
                raise HTTPException(409, "参考图已失效")
            refs.append({**r, "id": str(uuid4())})
        if len(refs) != len(choice.refs):
            raise HTTPException(422, "只能选择该镜头已确认的参考图")
        inputs["references"] = [{k: v for k, v in r.items() if k != "id"} for r in refs]
        items.append(
            {
                "id": str(uuid4()),
                "shot_id": str(shot.id),
                "episode": ep,
                "code": shot.code,
                "task": str(t.id),
                "title": t.title,
                "due": t.due.isoformat() if t.due else None,
                "owner": str(t.owner_id),
                "revision": t.revision,
                "inputs": inputs,
                "refs": refs,
                "delivered": None,
            }
        )
    return items


def issue(db, key, data, items, previous=None):
    source = previous or data
    s = ExternalShare(
        id=uuid4(),
        project_id=key,
        actor_id=actor(db).id,
        by=releases.identity(db),
        items=items,
        recipient=data.recipient,
        expires=datetime.now(UTC) + timedelta(days=data.days),
        **{name: getattr(source, name) for name in ("title", "brief", "kind", "comment", "download")},
    )
    db.add(s)
    activity(
        db,
        key,
        "改派外部协作" if previous else "发布外部协作",
        s.id,
        kind=s.kind,
        recipient=s.recipient,
        count=len(items),
        previous=str(previous.id) if previous else None,
        comment=s.comment,
        download=s.download,
        expires=s.expires.isoformat(),
    )
    db.flush()
    token = issue_token(db, s)
    db.commit()
    return {"id": s.id, "token": token}


@router.post(BASE, status_code=201)
def publish(key: str, data: Publish, db: Database):
    require(db, key, MANAGE)
    if not enabled():
        raise HTTPException(403, "外部分享已暂停")
    releases.project(db, key, write=True, lock=True)
    if data.kind == "client":
        if data.tasks or not data.versions or data.download:
            raise HTTPException(422, "客户审片单仅支持指定版本的播放副本")
        items = client_items(db, key, data.versions)
    else:
        if data.versions or not data.tasks or data.comment:
            raise HTTPException(422, "请为外包选择视频任务")
        items = vendor_items(db, key, data.tasks)
    return issue(db, key, data, items)


@router.post(LINK + "/revoke")
def revoke(key: str, uid: UUID, data: Reason, db: Database):
    s = target(db, key, uid)
    if not s.revoked:
        retire(s, data.reason)
        activity(db, key, "撤销外部协作", s.id, reason=data.reason, recipient=s.recipient)
        db.commit()
    return {"id": uid}


@router.post(LINK + "/reassign", status_code=201)
def reassign(key: str, uid: UUID, data: Reassign, db: Database):
    require(db, key, MANAGE)
    if not enabled():
        raise HTTPException(403, "外部分享已暂停")
    releases.project(db, key, write=True, lock=True)
    tasks.lock_plan(db, key)
    s = target(db, key, uid)
    if s.kind == "client" and not releases.authorized(db, key):
        raise HTTPException(403, "仅签发人可发布客户审片单")
    if status(db, s) != "active":
        raise HTTPException(409, "请重新创建分享")
    items = [{**row, "id": str(uuid4())} for row in s.items if not row.get("delivered")]
    if not items:
        raise HTTPException(409, "任务已全部交付")
    retire(s, data.reason)
    activity(db, key, "撤销外部协作", uid, recipient=s.recipient, reason=data.reason)
    return issue(db, key, data, items, s)


@router.post(GUEST + "/open")
def open_link(uid: UUID, data: Invite, request: Request, response: Response, db: Raw):
    token = data.token.get_secret_value()
    s = guest(db, uid, request, token=token)
    response.set_cookie(
        COOKIE,
        session_code(token),
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path=f"/api/v1/guest/{uid}",
        max_age=max(1, int((s.expires - datetime.now(UTC)).total_seconds())),
    )
    return {"ok": True}


@router.get(GUEST)
def inspect_invitation(uid: UUID, request: Request, db: Raw):
    s = guest(db, uid, request)
    notes = db.scalars(select(ExternalNote).where(ExternalNote.share_id == uid).order_by(ExternalNote.created))
    return projection(s, notes)


@router.post(ITEM + "/notes", status_code=201)
def comment(uid: UUID, item: UUID, data: Comment, request: Request, db: Raw):
    s = guest(db, uid, request, write=True)
    row = selected(s, item, "client")
    if not s.comment:
        raise HTTPException(403, "分享未开放评论")
    if data.drawing and data.time_ms is None:
        raise HTTPException(422, "请先定位画面时间")
    v = db.get(MediaVersion, UUID(row["version_id"]))
    check_time(db, v, data.time_ms)
    values = data.model_dump(mode="json", exclude={"request_id"})
    old = db.scalar(
        select(ExternalNote).where(ExternalNote.share_id == uid, ExternalNote.request_id == data.request_id)
    )
    if old:
        if old.item != item or any(getattr(old, k) != val for k, val in values.items()):
            raise HTTPException(409, "该提交编号已用于其他内容")
        return {"id": old.id}
    note = ExternalNote(id=uuid4(), share_id=uid, item=item, request_id=data.request_id, **values)
    db.add(note)
    for user in tasks.allowed_ids(db, s.project_id, MANAGE):
        db.add(
            Notice(
                account_id=user,
                project_id=s.project_id,
                body=f"客户意见 · {row['code']} V{row['number']}",
                url=f"/?project={s.project_id}&view=collaboration&share={uid}",
            )
        )
    db.commit()
    return {"id": note.id}


@router.post(LINK + "/notes/{note_id}/convert")
def convert(key: str, uid: UUID, note_id: UUID, data: Convert, db: Database):
    s = target(db, key, uid, lock=False)
    n = db.get(ExternalNote, note_id, with_for_update=True)
    if not n or n.share_id != uid:
        raise missing()
    if n.event_id:
        if (
            db.get(ReviewEvent, n.event_id).message != data.message
            or bool(db.get(ReviewIssue, n.event_id)) != data.blocking
        ):
            raise HTTPException(409, "此意见已转入内部审核")
        return {"event_id": n.event_id}
    row = selected(s, n.item, "client")
    v = db.get(MediaVersion, UUID(row["version_id"]))
    shot = db.get(Shot, v.shot_id)
    ep, shot = note_target(db, shot.board_id, shot.id, exclusive=True)
    if ep.project_id != key:
        raise missing()
    event = ReviewEvent(
        version_id=v.id,
        actor_id=actor(db).id,
        reviewer=releases.identity(db),
        action="意见",
        message=data.message,
        category="综合",
        owner="",
        priority="普通",
        time_ms=n.time_ms,
        drawing=n.drawing,
    )
    db.add(event)
    db.flush()
    n.event_id = event.id
    if data.blocking:
        issues.advance(ep, shot, ep.revision, shot.revision)
        issues.open_issue(db, ep, shot, event.id, v)
    tasks.reviewed(db, key, shot, v, event)
    activity(db, key, "转入客户意见", uid, note=str(n.id), version=str(v.id), event=event.id, blocking=data.blocking)
    db.commit()
    return {"event_id": n.event_id}
