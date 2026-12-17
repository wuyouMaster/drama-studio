"""Manual production assignments and linked return/review tasks."""

from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import select

from .access import ADMIN, CHECK, MAKE, MANAGE, WORK, Database, actor, people, require, roster, tell
from .models import Board, Episode, Project, Shot, Task
from .studio import FormData, Title, finish, guard

router = APIRouter(prefix="/api/v1/projects/{key}/tasks")


class Plan(FormData):
    title: Title
    stage: Literal["策划", "剧本", "分镜", "资产", "视频", "声音", "剪辑", "审核", "交付", "其他"]
    priority: Literal["普通", "紧急"] = "普通"
    details: str = Field("", max_length=4000)
    owner_id: UUID
    board_id: str | None = None
    shot_id: UUID | None = None
    due: date | None = None


class Step(FormData):
    action: Literal["开始制作", "提交验收", "验收通过", "退回修改", "取消任务", "重新打开"]
    message: str = Field("", max_length=2000)


def writable(db, key, roles):
    role = require(db, key, roles)
    project = db.get(Project, key)
    if not project or project.archived:
        raise HTTPException(409, "项目不可用或已归档")
    return role


def allowed_ids(db, key, roles):
    return {u.id for u, r in people(db, key) if u.admin or r in roles}


def record(db, t, action, message="", extra=()):
    user = actor(db)
    t.history = [
        {
            "at": datetime.now(UTC).isoformat(),
            "by": f"{user.name} · {user.username}",
            "action": action,
            "message": message,
        },
        *(t.history or []),
    ]
    db.flush()
    url = f"/?project={t.project_id}&view=tasks&task={t.id}"
    recipients = allowed_ids(db, t.project_id, MANAGE) | {t.owner_id} | set(extra)
    tell(db, t.project_id, recipients, f"{user.name} · {action} · {t.title}", url)


@router.get("")
def dashboard(key: str, db: Database):
    require(db, key)
    project = db.get(Project, key)
    if not project:
        raise HTTPException(404, "项目不存在")
    eps = {
        e.board_id: {"id": e.board_id, "number": e.number, "title": title, "archived": e.archived, "shots": []}
        for e, title in db.execute(
            select(Episode, Board.subtitle).join(Board).where(Episode.project_id == key).order_by(Episode.number)
        )
    }
    codes = {}
    for uid, bid, code, archived in db.execute(
        select(Shot.id, Shot.board_id, Shot.code, Shot.archived)
        .where(Shot.board_id.in_(eps.keys()))
        .order_by(Shot.position)
    ):
        codes[uid] = code
        if not archived:
            eps[bid]["shots"].append({"id": uid, "code": code})
    rows = []
    for t in db.scalars(select(Task).where(Task.project_id == key).order_by(Task.updated.desc())):
        rows.append({**{c.name: getattr(t, c.name) for c in Task.__table__.columns}, "code": codes.get(t.shot_id)})
    return {
        "title": project.title,
        "archived": project.archived,
        "tasks": rows,
        "members": roster(db, key),
        "episodes": list(eps.values()),
    }


@router.post("", status_code=201)
@router.put("/{tid}")
def plan(key: str, data: Plan, db: Database, tid: UUID | None = None, revision: int | None = None):
    writable(db, key, MANAGE)
    if data.owner_id not in allowed_ids(db, key, WORK):
        raise HTTPException(422, "请选择本项目可工作的成员")
    if data.board_id is not None:
        ep = db.get(Episode, data.board_id)
        if not ep or ep.project_id != key or ep.archived:
            raise HTTPException(422, "请选择本项目有效分集")
    if data.shot_id:
        shot = db.get(Shot, data.shot_id)
        if not shot or shot.archived or shot.board_id != data.board_id:
            raise HTTPException(422, "请选择对应分集的镜头")
    previous = None
    if tid:
        t = guard(db.get(Task, tid, with_for_update=True), revision)
        if t.project_id != key or t.version_id or t.status in ("已完成", "已取消"):
            raise HTTPException(409, "该任务不可编辑")
        previous = t.owner_id
    else:
        t = Task(project_id=key)
        db.add(t)
    for k, v in data.model_dump().items():
        setattr(t, k, v)
    user = next(u for u, _ in people(db, key) if u.id == t.owner_id)
    record(
        db, t, "更新任务" if tid else "分配任务", f"{user.name} · {user.username} · {t.due or '未定截止日'}", [previous]
    )
    return finish(db, t.id)


@router.post("/{tid}/actions")
def transition(key: str, tid: UUID, revision: int, data: Step, db: Database):
    role = writable(db, key, WORK)
    task = guard(db.get(Task, tid, with_for_update=True), revision)
    if task.project_id != key or task.version_id:
        raise HTTPException(409, "视频返工请在回片审核页处理")
    action = data.action
    if role not in (ADMIN, "制片") and (task.owner_id != actor(db).id or action not in ("开始制作", "提交验收")):
        raise HTTPException(403, "只有负责人可执行任务，验收和调整由制片负责")
    transitions = {
        "开始制作": (("待开始",), "进行中"),
        "提交验收": (("进行中",), "待验收"),
        "验收通过": (("待验收",), "已完成"),
        "退回修改": (("待验收",), "进行中"),
        "取消任务": (("待开始", "进行中", "待验收"), "已取消"),
        "重新打开": (("已取消", "已完成"), "待开始"),
    }
    valid, target = transitions[action]
    if task.status not in valid:
        raise HTTPException(409, "当前状态无法执行该操作")
    if action == "退回修改" and not data.message:
        raise HTTPException(422, "请说明修改要求")
    task.status = target
    record(db, task, action, data.message)
    return finish(db, tid)


def video_url(key, video):
    return f"/?project={key}&view=reviews&shot={video.shot_id}&version={video.id}"


def submitted(db, key, shot, video):
    user = actor(db)
    if video.replaces:
        t = db.scalar(select(Task).where(Task.version_id == video.replaces).with_for_update())
        if t:
            if t.owner_id and t.owner_id != user.id:
                require(db, key, MANAGE)
            t.version_id = video.id
            t.status = "待验收"
            t.revision += 1
            record(db, t, "重交复审", video.note)
    tell(
        db,
        key,
        allowed_ids(db, key, CHECK),
        f"{user.name} 提交 {shot.code} · V{video.number} {video.review}",
        video_url(key, video),
    )


def reviewed(db, key, shot, video, data):
    user = actor(db)
    action = data.action
    task = db.scalar(select(Task).where(Task.version_id == video.id).with_for_update())
    old = task.owner_id if task else None
    if action == "开始返工" and old and old != user.id:
        require(db, key, CHECK)
    if action in ("退回返工", "更新返工", "开始返工"):
        if not task:
            task = Task(
                project_id=key,
                board_id=shot.board_id,
                shot_id=shot.id,
                version_id=video.id,
                title=f"{shot.code} · 视频返工",
                stage="返工",
                priority=data.priority,
                details="",
            )
            db.add(task)
        else:
            task.revision += 1
        if action != "开始返工" or not old:
            uid = data.owner_id
            if action == "开始返工":
                uid = user.id if user.id in allowed_ids(db, key, MAKE) else None
            if uid and uid not in allowed_ids(db, key, MAKE):
                raise HTTPException(422, "请选择本项目的制作或制片成员")
            task.owner_id = uid
        if action != "开始返工":
            task.priority = data.priority
            if data.message:
                task.details = data.message
        elif not task.priority:
            task.priority = data.priority
        data.priority = task.priority
        task.status = "进行中" if video.review == "返工中" else "待开始"
        if task.owner_id:
            assignee = next(u for u, _ in people(db, key) if u.id == task.owner_id)
            data.owner = f"{assignee.name} · {assignee.username}"
        record(db, task, action, data.message, [old])
    elif task and action in ("撤回返工", "通过", "通过并采用") and task.status not in ("已完成", "已取消"):
        task.status = "已取消" if action == "撤回返工" else "已完成"
        task.revision += 1
        record(db, task, action, data.message)
    tell(
        db,
        key,
        [video.uploader_id],
        f"{user.name} · {shot.code} V{video.number} · {action} {data.message[:80]}",
        video_url(key, video),
    )
