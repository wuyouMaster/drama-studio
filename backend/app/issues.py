"""Review notes stay immutable. Their blockers follow the shot through resubmission."""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select

from .access import CHECK, MAKE, activity, actor, require, tell
from .models import MediaVersion, ReviewEvent, ReviewIssue, Task
from .studio import FormData, finish
from .tasks import allowed_ids, video_url

OPEN = {"待处理", "已回应"}


class Response(FormData):
    request_id: UUID
    action: Literal["列为阻塞", "回应问题", "复核通过", "仍需修改", "豁免问题", "重开问题"]
    message: str = Field("", max_length=4000)


def blocked_shots(db, shot_ids) -> set[UUID]:
    return set(
        db.scalars(
            select(ReviewIssue.shot_id)
            .where(ReviewIssue.shot_id.in_(list(shot_ids)), ReviewIssue.status.in_(OPEN))
            .distinct()
        )
    )


def _last_reply_by(issue, uid):
    # Returning a reply or reopening the issue must not let its author
    # immediately waive their own work by changing the status first.
    return next((row["actor_id"] for row in reversed(issue.history) if row["action"] == "回应问题"), None) == str(uid)


def grouped(db, shot_ids, independent):
    items = defaultdict(list)
    for issue in db.scalars(
        select(ReviewIssue).where(ReviewIssue.shot_id.in_(list(shot_ids))).order_by(ReviewIssue.event_id)
    ):
        items[issue.shot_id].append(
            {
                "event_id": issue.event_id,
                "status": issue.status,
                "open": issue.status in OPEN,
                "self_reply_blocked": independent and _last_reply_by(issue, actor(db).id),
                "history": [{k: v for k, v in e.items() if k != "request_id"} for e in issue.history],
            }
        )
    return items


def advance(ep, shot, revision, shot_revision):
    # Caller holds the same exclusive episode and shot locks as an approval.
    # Check only after replay detection so a lost response can safely be retried.
    if (shot_revision is None and ep.revision != revision) or (
        shot_revision is not None and shot.revision != shot_revision
    ):
        raise HTTPException(409, "该镜头已有变更，请核对最新状态后重试")
    shot.revision += 1
    ep.revision += 1


def open_issue(db, ep, shot, event_id, video):
    item = ReviewIssue(event_id=event_id, shot_id=shot.id, status="待处理", direct=True, history=[])
    db.add(item)
    activity(db, ep.project_id, "列为阻塞", shot.id, code=shot.code, version=str(video.id), event=event_id)


def update(db, ep, shot, video, event_id, data, revision, shot_revision, solo):
    """Each response is anchored to both the source note and the exact take checked."""
    key = ep.project_id
    me = actor(db)
    action = data.action
    require(db, key, MAKE if action == "回应问题" else CHECK)
    event = db.scalar(
        select(ReviewEvent)
        .join(MediaVersion, ReviewEvent.version_id == MediaVersion.id)
        .where(
            ReviewEvent.id == event_id,
            ReviewEvent.action.in_(["意见", "退回返工"]),
            MediaVersion.shot_id == shot.id,
            MediaVersion.slot == "video",
        )
    )
    if not event:
        raise HTTPException(404, "未找到本镜原意见")
    issue = db.get(ReviewIssue, event_id)
    if issue:
        for entry in issue.history:
            if entry["actor_id"] == str(me.id) and entry["request_id"] == str(data.request_id):
                if (entry["version"], entry["action"], entry["message"]) != (str(video.id), action, data.message):
                    raise HTTPException(409, "该复核请求编号已用于其他内容")
                return finish(db, event_id, replayed=True, shot_revision=entry["shot_revision"])
    advance(ep, shot, revision, shot_revision)
    # Resolve only against the latest descendant of the version the note was written on.
    successors = dict(
        db.execute(
            select(MediaVersion.replaces, MediaVersion.id).where(
                MediaVersion.shot_id == shot.id, MediaVersion.replaces.is_not(None), MediaVersion.slot == "video"
            )
        ).all()
    )
    target = event.version_id
    while target in successors:
        target = successors.pop(target)
    if target != video.id:
        raise HTTPException(409, "请在该问题对应的最新重交版本上处理")
    if action not in ("列为阻塞", "复核通过") and not data.message:
        raise HTTPException(422, "请填写回应或处理理由")
    personal = False
    if action == "列为阻塞":
        if issue:
            raise HTTPException(409, "这条意见已经列为阻塞")
        issue = ReviewIssue(event_id=event_id, shot_id=shot.id, status="待处理", direct=False, history=[])
        db.add(issue)
    else:
        if not issue:
            raise HTTPException(404, "未找到本镜阻塞问题")
        allowed, status = {
            "回应问题": (OPEN, "已回应"),
            "复核通过": ({"已回应"}, "已复核"),
            "仍需修改": ({"已回应"}, "待处理"),
            "豁免问题": (OPEN, "已豁免"),
            "重开问题": ({"已复核", "已豁免"}, "待处理"),
        }[action]
        if issue.status not in allowed:
            raise HTTPException(409, "该问题当前状态无法执行此操作")
        if action in ("复核通过", "豁免问题"):
            own_reply = _last_reply_by(issue, me.id)
            personal = own_reply or video.uploader_id == me.id
            if personal and not solo:
                raise HTTPException(403, "本人回应或交付的问题请由其他审核人复核")
        issue.status = status

    issue.history = [
        *issue.history,
        {
            "action": action,
            "message": data.message,
            "by": f"{me.name} · {me.username}",
            "actor_id": str(me.id),
            "created": datetime.now(UTC).isoformat(),
            "request_id": str(data.request_id),
            "version": str(video.id),
            "number": video.number,
            "shot_revision": shot.revision,
            "personal": personal,
        },
    ]
    activity(
        db,
        key,
        action,
        shot.id,
        code=shot.code,
        version=str(video.id),
        number=video.number,
        personal=personal,
        event=event_id,
    )
    if action == "回应问题":
        recipients = allowed_ids(db, key, CHECK)
    else:
        owner = db.scalar(select(Task.owner_id).where(Task.version_id == video.id))
        recipients = {owner, video.uploader_id} & allowed_ids(db, key, MAKE)
    tell(db, key, recipients, f"{me.name} · {shot.code} V{video.number} · {action} #{event_id}", video_url(key, video))
    return finish(db, event_id, replayed=False, shot_revision=shot.revision)
