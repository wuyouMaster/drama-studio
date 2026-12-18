from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from .access import MAKE, MANAGE, Database, activity, actor, admin, permissions, require
from .episodes import new_episode, project_library
from .models import Board, Episode, Project, Scene, Shot

router = APIRouter(prefix="/api/v1")

Title = Annotated[str, Field(min_length=1, max_length=100)]
Code = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,32}$")]


class FormData(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid", str_max_length=12000)


class ProjectData(FormData):
    title: Title
    description: str = Field("", max_length=1000)


class NewProject(ProjectData):
    first_episode: Title | None = None


class EpisodeData(FormData):
    title: Title
    number: int = Field(ge=1, le=9999)
    synopsis: str = Field("", max_length=2000)
    status: Literal["分镜中", "制作中", "待审核", "已完成"] = "分镜中"


class SceneData(FormData):
    title: Title
    aim: str = ""
    axis: str = ""
    state: str = ""


class ShotData(FormData):
    镜号: Code
    场: Code
    场次: SceneData | None = None
    净帧: int = Field(ge=1, le=86400)
    动作: str
    首帧: str = ""
    尾帧: str = ""
    景别与机位: str = ""
    运镜: str = ""
    角色: str = ""
    台词: str = ""
    录音方式: str = ""
    声画偏移: str = ""
    声音切点: str = ""
    接法: str = ""
    核对: str = ""
    参考编号: str = ""
    首图提示: str = ""
    尾图提示: str = ""
    H3提示: str = ""
    随机种子: int = Field(0, ge=0, le=9007199254740991)
    候选生成帧: int = Field(0, ge=0, le=86400)


def guard(item, revision):
    if not item:
        raise HTTPException(404, "记录不存在")
    if item.revision != revision:
        raise HTTPException(409, "内容已在其他窗口更新。请复制未保存的修改，刷新页面后重试。")
    item.revision += 1
    return item


def lock_episode(db, key, revision, allow_archived=False, allowed=MAKE):
    ep = db.get(Episode, key, with_for_update=True, populate_existing=True)
    if not ep:
        raise HTTPException(404, "记录不存在")
    require(db, ep.project_id, allowed)
    if db.get(Project, ep.project_id, populate_existing=True).archived or (ep.archived and not allow_archived):
        raise HTTPException(409, "请先恢复已归档的项目或分集")
    return guard(ep, revision if revision is not None else ep.revision)


def lock_target(db, key, uid, revision, shot_revision, allowed=MAKE):
    # Retain the aggregate counter for legacy clients and structural changes.
    # New clients compare the actual shot, even after a different shot changed.
    ep = lock_episode(db, key, revision if shot_revision is None else None, allowed=allowed)
    shot = db.scalar(
        select(Shot)
        .where(Shot.id == uid, Shot.board_id == key)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not shot or shot.archived:
        raise HTTPException(404, "未找到可用镜头")
    if shot_revision is not None and shot.revision != shot_revision:
        raise HTTPException(409, "该镜头已有变更，请核对最新状态后重试")
    shot.revision += 1
    return ep, shot


def require_shot(db, key, uid):
    shot = db.get(Shot, uid)
    if not shot or shot.board_id != key:
        raise HTTPException(404, "此分集没有该镜头")
    return shot


def finish(db, key, **result):
    db.commit()
    return dict(id=key, **result)


@router.get("/projects")
def projects(db: Database):
    user = actor(db)
    roles = permissions(db, user)
    return [p for p in project_library(db) if user.admin or p["id"] in roles]


@router.post("/projects", status_code=201)
def create_project(data: NewProject, db: Database):
    admin(db)
    key = str(uuid4())
    db.add(Project(id=key, title=data.title, description=data.description))
    if data.first_episode:
        db.flush()
        ep = new_episode(db, key, 1, data.first_episode)
        return finish(db, key, episode=ep.board_id)
    return finish(db, key)


@router.put("/projects/{key}")
def edit_project(key: str, revision: int, data: ProjectData, db: Database):
    require(db, key, MANAGE)
    obj = guard(db.get(Project, key, with_for_update=True), revision)
    obj.title, obj.description = data.title, data.description
    return finish(db, key)


@router.put("/projects/{key}/archive")
def archive_project(key: str, revision: int, archived: bool, db: Database):
    require(db, key, MANAGE)
    guard(db.get(Project, key, with_for_update=True), revision).archived = archived
    if archived:
        from .share_access import invalidate

        invalidate(db, key=key)
    return finish(db, key)


def check_number(db, project, number, exclude=None):
    obj = db.scalar(select(Episode).where(Episode.project_id == project, Episode.number == number))
    if obj and obj.board_id != exclude:
        raise HTTPException(409, "该集号已使用，请换一个集号。归档分集保留原集号。")


@router.post("/projects/{key}/episodes", status_code=201)
def create_episode(key: str, data: EpisodeData, db: Database):
    require(db, key, MANAGE)
    project = db.get(Project, key, with_for_update=True)
    if not project or project.archived:
        raise HTTPException(409, "项目不存在或已归档")
    check_number(db, key, data.number)
    ep = new_episode(db, key, **data.model_dump())
    return finish(db, ep.board_id)


@router.put("/episodes/{key}")
def edit_episode(key: str, revision: int, data: EpisodeData, db: Database):
    ep = lock_episode(db, key, revision, allowed=MANAGE)
    db.get(Project, ep.project_id, with_for_update=True)
    check_number(db, ep.project_id, data.number, key)
    ep.number, ep.synopsis, ep.status = data.number, data.synopsis, data.status
    db.get(Board, key).subtitle = data.title
    return finish(db, key)


@router.put("/episodes/{key}/archive")
def archive_episode(key: str, revision: int, archived: bool, db: Database):
    ep = lock_episode(db, key, revision, True, MANAGE)
    ep.archived = archived
    if archived:
        from .share_access import invalidate

        ids = db.scalars(select(Shot.id).where(Shot.board_id == key))
        invalidate(db, key=ep.project_id, shots=set(map(str, ids)))
    return finish(db, key)


@router.put("/episodes/{key}/scenes/{code}")
def edit_scene(key: str, code: str, revision: int, data: SceneData, db: Database):
    ep = lock_episode(db, key, revision)
    scene = db.get(Scene, (key, code))
    if not scene:
        raise HTTPException(404, "场次不存在")
    scene.info = {**scene.info, **data.model_dump()}
    for shot in db.scalars(select(Shot).where(Shot.board_id == key, Shot.info["场"].as_string() == code)):
        shot.revision += 1
        activity(db, ep.project_id, "编辑场次", shot.id, code=shot.code)
    return finish(db, key)


@router.post("/episodes/{key}/shots", status_code=201)
@router.put("/episodes/{key}/shots/{uid}")
def save_shot(
    key: str, revision: int, data: ShotData, db: Database, uid: UUID | None = None, shot_revision: int | None = None
):
    if uid:
        from .origins import flag_pending, snapshot

        ep, previous = lock_target(db, key, uid, revision, shot_revision)
        before = snapshot(previous)
    else:
        ep = lock_episode(db, key, revision)
    shot = apply_shot(db, key, data, uid)
    if uid:
        flag_pending(db, shot, before)
    db.flush()
    activity(db, ep.project_id, "编辑分镜" if uid else "新增分镜", shot.id, code=shot.code)
    return finish(db, key, code=shot.code, shot_revision=shot.revision)


def apply_shot(db, key: str, data: ShotData, uid: UUID | None = None):
    existing = db.scalar(select(Shot).where(Shot.board_id == key, Shot.code == data.镜号))
    if existing and existing.id != uid:
        raise HTTPException(409, "镜号重复，请检查本集及已移出的镜头")
    scene = db.get(Scene, (key, data.场))
    if not scene:
        if not data.场次:
            raise HTTPException(422, "请填写新场次名称")
        position = db.scalar(select(func.max(Scene.position)).where(Scene.board_id == key))
        db.add(
            Scene(
                board_id=key, code=data.场, position=(position or 0) + 1, info=dict(k=data.场, **data.场次.model_dump())
            )
        )
    elif data.场次:
        raise HTTPException(409, "场号已使用，请选用已有场次或更换场号")
    if uid:
        shot = require_shot(db, key, uid)
        if shot.archived or data.场 != shot.info["场"]:
            raise HTTPException(409, "请在原场次编辑有效镜头")
    else:
        # Insert at the end of this scene, preserving contiguous scene groups.
        order = {s.code: s.position for s in db.scalars(select(Scene).where(Scene.board_id == key))}
        position = 0
        for other in db.scalars(select(Shot).where(Shot.board_id == key).order_by(Shot.position)):
            if order[other.info["场"]] <= order[data.场]:
                position = other.position + 1
            else:
                other.position += 1
        shot = Shot(
            id=uuid4(),
            board_id=key,
            position=position,
            info={"frames": None, "首尾图": "待出图", "source": data.镜号, "工作流": None, "对白区间": ""},
        )
        db.add(shot)
    shot.code = data.镜号
    info = {**shot.info, **data.model_dump(exclude={"场次"})}
    if any(info[k] != shot.info.get(k) for k in ("台词", "净帧", "角色", "声画偏移")):
        info["对白区间"] = "待校时" if data.台词 else ""
    if any(
        info[k] != shot.info.get(k)
        for k in (
            "镜号",
            "H3提示",
            "候选生成帧",
            "随机种子",
            "净帧",
            "动作",
            "台词",
            "角色",
            "首帧",
            "尾帧",
            "首图提示",
            "尾图提示",
            "运镜",
            "景别与机位",
        )
    ):
        info["工作流"] = None
    shot.info = info
    return shot


@router.put("/episodes/{key}/shots/{uid}/position")
def change_position(
    key: str, uid: UUID, revision: int, action: Literal["earlier", "later", "remove", "restore"], db: Database
):
    ep = lock_episode(db, key, revision)
    shot = require_shot(db, key, uid)
    if action in ("remove", "restore"):
        shot.archived = action == "remove"
        if shot.archived:
            from .share_access import invalidate

            invalidate(db, key=ep.project_id, shots={str(shot.id)})
        shot.revision += 1
        activity(db, ep.project_id, "移出分镜" if shot.archived else "恢复分镜", shot.id, code=shot.code)
    else:
        group = list(
            db.scalars(
                select(Shot)
                .where(Shot.board_id == key, ~Shot.archived, Shot.info["场"].as_string() == shot.info["场"])
                .order_by(Shot.position)
            )
        )
        if shot not in group:
            raise HTTPException(409, "请先恢复镜头")
        idx = group.index(shot) + (-1 if action == "earlier" else 1)
        if not 0 <= idx < len(group):
            raise HTTPException(409, "已到本场边界")
        other = group[idx]
        shot.position, other.position = other.position, shot.position
    return finish(db, key, code=shot.code)
