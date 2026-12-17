"""Review decisions are scoped to a video version, never to its filename or shot code."""

from collections import defaultdict
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import select

from .access import CHECK, WORK, actor, require, roster
from .catalog import shot_resources
from .episodes import versions_for
from .models import Board, Episode, MediaVersion, Project, ReviewEvent, Shot, Task
from .studio import Database, FormData, finish, lock_episode, require_shot
from .tasks import reviewed

router = APIRouter(prefix="/api/v1")


class Decision(FormData):
    action: Literal["意见", "通过", "通过并采用", "退回返工", "开始返工", "更新返工", "撤回返工"]
    message: str = Field("", max_length=4000)
    category: Literal["综合", "人物", "道具", "动作", "连戏", "口型", "声音", "画面"] = "综合"
    reviewer: str = Field("", max_length=80)
    owner_id: UUID | None = None
    owner: str = Field("", max_length=80)
    priority: Literal["普通", "紧急"] = "普通"
    time_ms: int | None = Field(None, ge=0, le=2_147_483_647)


def choose_video(db, video):
    current = db.scalar(
        select(MediaVersion).where(
            MediaVersion.shot_id == video.shot_id, MediaVersion.slot == "video", MediaVersion.active
        )
    )
    if current and current != video:
        current.active = False
        db.flush()
    video.active = True


@router.post("/episodes/{key}/shots/{uid}/versions/{version}/reviews")
def decide(key: str, uid: UUID, version: UUID, revision: int, data: Decision, db: Database):
    ep = lock_episode(db, key, revision, allowed=WORK if data.action in ("开始返工", "意见") else CHECK)
    data.reviewer = f"{actor(db).name} · {actor(db).username}"
    data.owner = ""
    shot = require_shot(db, key, uid)
    v = db.get(MediaVersion, version)
    if shot.archived or not v or v.shot_id != uid or v.slot != "video":
        raise HTTPException(404, "未找到对应的回片版本")
    action = data.action
    if action in ("意见", "退回返工", "撤回返工") and not data.message:
        raise HTTPException(422, "请填写审核意见或原因")
    if v.review == "已重交" and action != "意见":
        raise HTTPException(409, "该版已有重交回片，请审核新版")
    if action in ("通过", "通过并采用", "退回返工"):
        if v.review not in ("待审核", "待复审", "已通过"):
            raise HTTPException(409, "请重交新版或撤回返工后再审核")
        if action == "退回返工":
            v.review = "待返工"
            v.active = False
        else:
            v.review = "已通过"
            if action == "通过并采用":
                choose_video(db, v)
    elif action in ("开始返工", "更新返工", "撤回返工"):
        if v.review not in ("待返工", "返工中") or (action == "开始返工" and v.review != "待返工"):
            raise HTTPException(409, "此版本当前没有对应的返工任务")
        if action == "开始返工":
            v.review = "返工中"
        if action == "撤回返工":
            v.review = "待复审" if v.replaces else "待审核"
    reviewed(db, ep.project_id, shot, v, data)
    db.add(ReviewEvent(version_id=v.id, **data.model_dump(exclude={"owner_id"})))
    return finish(db, version)


@router.get("/projects/{key}/reviews")
def queue(key: str, db: Database):
    require(db, key)
    project = db.get(Project, key)
    if not project:
        raise HTTPException(404, "项目不存在")
    episodes = list(
        db.scalars(select(Episode).where(Episode.project_id == key, ~Episode.archived).order_by(Episode.number))
    )
    keys = [ep.board_id for ep in episodes]
    references = shot_resources(db, keys)
    videos = versions_for(db, keys, video_only=True)
    posters = {
        uid: str(img)
        for uid, img in db.execute(
            select(MediaVersion.shot_id, MediaVersion.preview_id)
            .join(Shot)
            .where(
                Shot.board_id.in_(keys),
                MediaVersion.slot == "S",
                MediaVersion.active,
                MediaVersion.preview_id.is_not(None),
            )
        )
    }
    owners = {
        str(vid): uid
        for vid, uid in db.execute(
            select(Task.version_id, Task.owner_id).where(Task.project_id == key, Task.version_id.is_not(None))
        )
    }
    history = defaultdict(list)
    for event in db.scalars(
        select(ReviewEvent)
        .join(MediaVersion, ReviewEvent.version_id == MediaVersion.id)
        .join(Shot, Shot.id == MediaVersion.shot_id)
        .where(Shot.board_id.in_(keys), ~Shot.archived)
        .order_by(ReviewEvent.id.desc())
    ):
        history[str(event.version_id)].append({c.name: getattr(event, c.name) for c in ReviewEvent.__table__.columns})
    rows = []
    for shot, ep, title in db.execute(
        select(Shot, Episode, Board.subtitle)
        .join(Episode, Episode.board_id == Shot.board_id)
        .join(Board, Board.id == Shot.board_id)
        .where(Shot.board_id.in_(keys), ~Shot.archived)
        .order_by(Episode.number, Shot.position)
    ):
        versions = videos[shot.id]
        for v in versions:
            v["owner_id"] = owners.get(v["id"])
            v["events"] = history[v["id"]]
        rows.append(
            {
                "id": shot.id,
                "poster": posters.get(shot.id),
                "resources": references[shot.id],
                "code": shot.code,
                "board": shot.board_id,
                "number": ep.number,
                "title": title,
                "revision": ep.revision,
                "scene": shot.info["场"],
                "action": shot.info["动作"],
                "dialogue": shot.info["台词"],
                "check": shot.info["核对"],
                "videos": versions,
            }
        )
    return {"members": roster(db, key), "title": project.title, "archived": project.archived, "shots": rows}
