"""Review decisions are scoped to a video version, never to its filename or shot code."""

from collections import defaultdict
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from . import issues, review_pages
from .access import CHECK, MAKE, WORK, activity, actor, require, roster
from .catalog import shot_resources
from .episodes import versions_for
from .ink import Drawing
from .media import known_duration, set_active
from .models import (
    Account,
    Board,
    Episode,
    MediaVersion,
    ProductionEvent,
    Project,
    ReviewEvent,
    ReviewIssue,
    Shot,
    Task,
)
from .studio import Database, FormData, finish, lock_target
from .tasks import reviewed

router = APIRouter(prefix="/api/v1")


class Decision(FormData):
    blocking: bool = False
    request_id: UUID | None = None
    action: Literal["意见", "核对输入", "通过", "通过并采用", "退回返工", "开始返工", "更新返工", "撤回返工"]
    message: str = Field("", max_length=4000)
    category: Literal["综合", "人物", "道具", "动作", "连戏", "口型", "声音", "画面"] = "综合"
    reviewer: str = Field("", max_length=80)
    owner_id: UUID | None = None
    owner: str = Field("", max_length=80)
    priority: Literal["普通", "紧急"] = "普通"
    time_ms: int | None = Field(None, ge=0, le=2_147_483_647)
    drawing: Drawing | None = None


def solo_admin(db, members):
    # A sole administrator can still run a personal project. Team approvals must be independent.
    user = actor(db)
    return user.admin and not any(
        m["id"] != user.id and not m["temporary"] and m["role"] in CHECK | {"管理员"} for m in members
    )


def note_target(db, key, uid, exclusive=False):
    lock = True if exclusive else {"read": True}
    ep = db.get(Episode, key, with_for_update=lock)
    if not ep:
        raise HTTPException(404, "记录不存在")
    require(db, ep.project_id, WORK)
    if ep.archived or db.get(Project, ep.project_id).archived:
        raise HTTPException(409, "请先恢复已归档的项目或分集")
    shot = db.get(Shot, uid, with_for_update=lock)
    if not shot or shot.board_id != key or shot.archived:
        raise HTTPException(404, "未找到可用镜头")
    return ep, shot


def check_time(db, v, value):
    if value is None:
        return
    length = known_duration(db, v)
    if not length:
        raise HTTPException(422, "尚未确认片长，请先移除时间标记")
    if value >= length:
        raise HTTPException(422, "标记时间超出视频时长，请重新定位")


def add_note(db, ep, shot, v, data, revision, shot_revision):
    values = dict(version_id=v.id, actor_id=actor(db).id, **data.model_dump(exclude={"owner_id", "blocking"}))
    # Unique per principal, even if two identical submissions reach different API processes.
    query = insert(ReviewEvent).values(**values).on_conflict_do_nothing(constraint="review_request_once")
    event_id = db.scalar(query.returning(ReviewEvent.id))
    replay = event_id is None
    if replay:
        old = db.scalar(
            select(ReviewEvent).where(ReviewEvent.actor_id == actor(db).id, ReviewEvent.request_id == data.request_id)
        )
        if not old or any(
            getattr(old, k) != values[k]
            for k in ("version_id", "action", "message", "category", "time_ms", "priority", "drawing")
        ):
            raise HTTPException(409, "该意见请求编号已用于其他内容")
        event_id = old.id
        issue = db.get(ReviewIssue, event_id)
        if bool(issue and issue.direct) != data.blocking:
            raise HTTPException(409, "该意见请求编号已用于其他内容")
    else:
        if data.blocking:
            issues.advance(ep, shot, revision, shot_revision)
            issues.open_issue(db, ep, shot, event_id, v)
        reviewed(db, ep.project_id, shot, v, data)
    return finish(db, v.id, event_id=event_id, replayed=replay, shot_revision=shot.revision, revision=ep.revision)


@router.post("/episodes/{key}/shots/{uid}/versions/{version}/reviews")
def decide(
    key: str, uid: UUID, version: UUID, revision: int, data: Decision, db: Database, shot_revision: int | None = None
):
    action = data.action
    if data.drawing and data.time_ms is None:
        raise HTTPException(422, "画面批注需要时间标记")
    if data.blocking and action != "意见":
        raise HTTPException(422, "仅追加意见时可以标记阻塞")
    if data.request_id and action != "意见":
        raise HTTPException(422, "请求编号仅用于追加意见")
    if action == "意见":
        ep, shot = note_target(db, key, uid, data.blocking)
        if data.blocking:
            require(db, ep.project_id, CHECK)
    else:
        if action in ("更新返工", "退回返工") and data.owner_id:
            db.get(Account, data.owner_id, with_for_update={"read": True}, populate_existing=True)
        allowed = {"开始返工": MAKE, "通过并采用": CHECK & MAKE}.get(action, CHECK)
        ep, shot = lock_target(db, key, uid, revision, shot_revision, allowed)
    data.reviewer = f"{actor(db).name} · {actor(db).username}"
    data.owner = ""
    v = db.get(MediaVersion, version)
    if shot.archived or not v or v.shot_id != uid or v.slot != "video":
        raise HTTPException(404, "未找到对应的回片版本")
    if action in ("意见", "核对输入", "退回返工", "撤回返工") and not data.message:
        raise HTTPException(422, "请填写审核意见或原因")
    check_time(db, v, data.time_ms)
    if action == "意见":
        return add_note(db, ep, shot, v, data, revision, shot_revision)
    self_review = v.uploader_id == actor(db).id and action in ("通过", "通过并采用", "撤回返工", "核对输入")
    if self_review and not solo_admin(db, roster(db, ep.project_id)):
        raise HTTPException(403, "本人交付的回片请由其他审核人复核")
    if v.review == "已重交":
        raise HTTPException(409, "该版已有重交回片，请审核新版")
    if action in ("通过", "通过并采用") and issues.blocked_shots(db, [uid]):
        raise HTTPException(409, "本镜仍有阻塞问题，请逐项复核或说明豁免理由")
    if action in ("通过", "通过并采用") and v.input_check:
        raise HTTPException(409, "交付使用了旧输入，请先核对差异并说明原因")
    if action == "核对输入":
        if not v.input_check or v.review not in ("待审核", "待复审"):
            raise HTTPException(409, "该版本当前无需核对输入")
        v.input_check = False
    elif action in ("通过", "通过并采用", "退回返工"):
        if v.review not in ("待审核", "待复审", "已通过"):
            raise HTTPException(409, "请重交新版或撤回返工后再审核")
        if action == "退回返工":
            v.review = "待返工"
            set_active(db, ep, shot, v, False)
        else:
            v.review = "已通过"
            if action == "通过并采用":
                set_active(db, ep, shot, v, True)
    elif action in ("开始返工", "更新返工", "撤回返工"):
        already_owned = (
            action == "开始返工"
            and v.review == "返工中"
            and db.scalar(select(Task.owner_id).where(Task.version_id == v.id)) is not None
        )
        if v.review not in ("待返工", "返工中") or already_owned:
            raise HTTPException(409, "此版本当前没有对应的返工任务")
        if action == "开始返工":
            v.review = "返工中"
        if action == "撤回返工":
            v.review = "待复审" if v.replaces else "待审核"
    reviewed(db, ep.project_id, shot, v, data)
    event = ReviewEvent(version_id=v.id, actor_id=actor(db).id, **data.model_dump(exclude={"owner_id", "blocking"}))
    db.add(event)
    db.flush()
    if action == "退回返工":
        from .releases import flag_returned

        flag_returned(db, ep.project_id, shot.id, v.id)
    activity(
        db,
        ep.project_id,
        action,
        uid,
        code=shot.code,
        version=str(v.id),
        number=v.number,
        owner=str(data.owner_id) if data.owner_id else None,
        personal=bool(self_review),
        event=event.id,
    )
    return finish(db, version, event_id=event.id, shot_revision=shot.revision, revision=ep.revision)


@router.post("/episodes/{key}/shots/{uid}/versions/{version}/issues/{event_id}")
def handle_issue(
    key: str,
    uid: UUID,
    version: UUID,
    event_id: int,
    revision: int,
    data: issues.Response,
    db: Database,
    shot_revision: int | None = None,
):
    ep, shot = note_target(db, key, uid, exclusive=True)
    video = db.get(MediaVersion, version)
    if not video or video.shot_id != uid or video.slot != "video":
        raise HTTPException(404, "未找到对应的回片版本")
    solo = solo_admin(db, roster(db, ep.project_id))
    return issues.update(db, ep, shot, video, event_id, data, revision, shot_revision, solo)


@router.get("/projects/{key}/reviews")
def queue(
    key: str,
    db: Database,
    size: int | None = Query(None, ge=1, le=60),
    page: int = Query(0, ge=0, le=10000000),
    focus: UUID | None = None,
    version: UUID | None = None,
    state: str = Query("all", max_length=24),
    board: str = "",
    q: str = Query("", max_length=200),
    labels: str = Query("", max_length=80),
    scene: str | None = None,
) -> dict:
    require(db, key)
    project = db.get(Project, key)
    if not project:
        raise HTTPException(404, "项目不存在")
    episodes = list(
        db.scalars(select(Episode).where(Episode.project_id == key, ~Episode.archived).order_by(Episode.number))
    )
    keys = [ep.board_id for ep in episodes]
    # Preserve the unpaged API for older clients. The web queue asks for a page,
    # while continuous playback loads only the requested scene, not a page slice.
    extra = {}
    restriction = True
    if scene is not None:
        if not board:
            raise HTTPException(422, "请选择分集")
        extra["scenes"] = review_pages.scenes(db, keys)
        restriction = (Shot.board_id == board) & (Shot.info["场"].as_string() == scene)
    elif size is not None:
        extra = review_pages.review_page(db, key, size, page, focus, version, state, board, q, labels)
        requested = {UUID(row[0]) for row in extra["entries"]}
        if focus:
            requested.add(focus)
        restriction = Shot.id.in_(requested)
    members = roster(db, key)
    independent = not solo_admin(db, members)
    snapshots = db.execute(
        select(Shot, Episode, Board.subtitle, Board.settings["fps"].as_integer())
        .join(Episode, Episode.board_id == Shot.board_id)
        .join(Board, Board.id == Shot.board_id)
        .where(Shot.board_id.in_(keys), ~Shot.archived, restriction)
        .order_by(Episode.number, Shot.position)
    ).all()
    ids = [shot.id for shot, *_ in snapshots]
    latest = {
        row.target: {"by": row.by, "action": row.action, "created": row.created}
        for row in db.execute(
            select(ProductionEvent.target, ProductionEvent.by, ProductionEvent.action, ProductionEvent.created)
            .where(ProductionEvent.project_id == key, ProductionEvent.target.in_([str(sid) for sid in ids]))
            .distinct(ProductionEvent.target)
            .order_by(ProductionEvent.target, ProductionEvent.id.desc())
        )
    }
    references = shot_resources(db, keys, ids)
    videos = versions_for(db, keys, video_only=True, shot_ids=ids)
    posters = {
        uid: str(img)
        for uid, img in db.execute(
            select(MediaVersion.shot_id, MediaVersion.preview_id)
            .join(Shot)
            .where(
                Shot.id.in_(ids),
                MediaVersion.slot == "S",
                MediaVersion.active,
                MediaVersion.preview_id.is_not(None),
            )
        )
    }
    mine = (
        set(
            db.scalars(
                select(MediaVersion.id)
                .join(Shot)
                .where(Shot.id.in_(ids), MediaVersion.uploader_id == actor(db).id, MediaVersion.slot == "video")
            )
        )
        if independent
        else set()
    )
    owners = {
        str(vid): uid
        for vid, uid in db.execute(
            select(Task.version_id, Task.owner_id).where(
                Task.project_id == key, Task.version_id.is_not(None), Task.shot_id.in_(ids)
            )
        )
    }
    history = defaultdict(list)
    for event in db.scalars(
        select(ReviewEvent)
        .join(MediaVersion, ReviewEvent.version_id == MediaVersion.id)
        .join(Shot, Shot.id == MediaVersion.shot_id)
        .where(Shot.id.in_(ids), ~Shot.archived)
        .order_by(ReviewEvent.id.desc())
    ):
        history[str(event.version_id)].append({c.name: getattr(event, c.name) for c in ReviewEvent.__table__.columns})
    rows = []
    problems = issues.grouped(db, (shot.id for shot, *_ in snapshots), independent)
    for shot, ep, title, fps in snapshots:
        versions = videos[shot.id]
        for v in versions:
            v["self_review_blocked"] = UUID(v["id"]) in mine
            v["owner_id"] = owners.get(v["id"])
            v["events"] = history[v["id"]]
        rows.append(
            {
                "id": shot.id,
                "frames": shot.info["净帧"],
                "fps": fps or 24,
                "issues": problems[shot.id],
                "poster": posters.get(shot.id),
                "resources": references[shot.id],
                "code": shot.code,
                "board": shot.board_id,
                "number": ep.number,
                "title": title,
                "revision": ep.revision,
                "shot_revision": shot.revision,
                "last_change": latest.get(str(shot.id)),
                "scene": shot.info["场"],
                "action": shot.info["动作"],
                "dialogue": shot.info["台词"],
                "check": shot.info["核对"],
                "videos": versions,
            }
        )
    return {**extra, "members": members, "title": project.title, "archived": project.archived, "shots": rows}
