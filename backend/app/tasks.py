"""Project assignments, explicit video deliveries and linked rework tasks."""

from collections import defaultdict
from datetime import UTC, date, datetime
from graphlib import CycleError, TopologicalSorter
from types import SimpleNamespace
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import or_, select, text
from sqlalchemy.orm import load_only

from .access import ADMIN, CHECK, MAKE, MANAGE, WORK, Database, activity, actor, people, require, roster, tell
from .models import Account, Board, Episode, MediaVersion, Project, Scene, Shot, Task
from .studio import FormData, Title, finish, guard

router = APIRouter(prefix="/api/v1/projects/{key}/tasks")
CLOSED = ("已完成", "已取消")
DELIVERABLE = ("待审核", "待复审", "已通过")


class Assignment(FormData):
    owner_id: UUID


Stage = Literal["策划", "剧本", "分镜", "资产", "视频", "声音", "剪辑", "审核", "交付", "其他"]


class Schedule(Assignment):
    stage: Stage
    requirement: Literal["说明", "视频"] | None = None
    priority: Literal["普通", "紧急"] = "普通"
    details: str = Field("", max_length=4000)
    start_date: date | None = None
    due: date | None = None
    check_inputs: bool = False
    prerequisite_stage: Stage | None = None
    prerequisites: list[UUID] = Field(default_factory=list, max_length=100)


class Plan(Schedule):
    title: Title
    board_id: str | None = None
    shot_id: UUID | None = None


class Step(FormData):
    action: Literal["开始制作", "提交验收", "验收通过", "退回修改", "取消任务", "重新打开"]
    message: str = Field("", max_length=2000)
    delivery_id: UUID | None = None


def writable(db, key, roles):
    role = require(db, key, roles)
    project = db.get(Project, key)
    if not project or project.archived:
        raise HTTPException(409, "项目不可用或已归档")
    return role


def lock_plan(db, key):
    # A multi-row cycle or a missing production stage has no single row to lock.
    # Serialize graph changes and fill-only batches, including the empty graph.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"), {"scope": "planning:" + key})
    project = db.get(Project, key, populate_existing=True)
    if not project or project.archived:
        raise HTTPException(409, "项目不可用或已归档")


def input_states(db, key, shots=None):
    from .inputs import readiness

    return readiness(db, key, shots)


def schedule_values(data, existing=None):
    result = data.model_dump(exclude={"prerequisites"})
    result["prerequisites"] = list(dict.fromkeys(map(str, data.prerequisites)))
    result["requirement"] = (
        "视频" if data.stage == "视频" else data.requirement or (existing.requirement if existing else "说明")
    )
    for option in ("start_date", "check_inputs", "prerequisites", "prerequisite_stage"):
        if option not in data.model_fields_set and existing is not None:
            # Edits from older clients must not silently remove dependency rules.
            result[option] = getattr(existing, option)
    if result["start_date"] and data.due and result["start_date"] > data.due:
        raise HTTPException(422, "计划开始日期不能晚于截止日期")
    if result["prerequisite_stage"] == data.stage:
        raise HTTPException(422, "同镜前置工序不能与当前工序相同")
    return result


def graph_tasks(db, key):
    return db.scalars(
        select(Task)
        .where(Task.project_id == key)
        .options(
            load_only(
                Task.id,
                Task.title,
                Task.stage,
                Task.shot_id,
                Task.status,
                Task.prerequisite_stage,
                Task.prerequisites,
                Task.check_inputs,
            )
        )
        .order_by(Task.id)
    ).all()


class Dependencies:
    """Resolve live same-shot stage references as well as explicit project task IDs."""

    def __init__(self, tasks):
        self.by_id = {str(t.id): t for t in tasks}
        self.by_stage = defaultdict(list)
        for task in self.by_id.values():
            if task.status != "已取消":
                self.by_stage[(task.shot_id, task.stage)].append(task)

    def same_stage(self, task):
        return self.by_stage.get((task.shot_id, task.prerequisite_stage), ())

    def validate(self):
        graph = TopologicalSorter()
        for tid, task in self.by_id.items():
            if task.status == "已取消":
                continue
            if any(uid not in self.by_id for uid in task.prerequisites):
                raise HTTPException(422, "请选择本项目的前置任务")
            graph.add(tid, *task.prerequisites, *(str(t.id) for t in self.same_stage(task)))
        try:
            graph.prepare()
        except CycleError:
            raise HTTPException(409, "前置任务不能指向自身或形成循环")

    def blockers(self, task, inputs):
        if task.status in CLOSED:
            return []
        missing = []
        for uid in task.prerequisites:
            previous = self.by_id.get(uid)
            if not previous or previous.status != "已完成":
                missing.append(previous.title if previous else "缺少前置任务")
        if task.prerequisite_stage:
            matches = self.same_stage(task)
            if not matches:
                missing.append(task.prerequisite_stage)
            missing.extend(t.title for t in matches if t.status != "已完成")
        if task.check_inputs:
            state = inputs.get(task.shot_id)
            if not state or not state["ready"]:
                missing.append(state["status"] if state else "未核对")
                if state:
                    missing.extend(state.get("missing", []))
        return list(dict.fromkeys(missing))


def ensure_ready(db, task):
    if not (task.check_inputs or task.prerequisites or task.prerequisite_stage):
        return
    key = task.project_id
    check_scope(db, key, task.board_id, task.shot_id)
    inputs = input_states(db, key, [task.shot_id]) if task.check_inputs else {}
    if Dependencies(graph_tasks(db, key)).blockers(task, inputs):
        raise HTTPException(409, "前置任务或参考尚未就绪，请先核对任务依赖")


def notify_dependents(db, source, previous):
    """Notify the current owner only when the last blocker clears or a new one appears."""
    if previous is None or (previous not in CLOSED and source.status not in CLOSED):
        return
    key = source.project_id
    linked = Task.prerequisites.contains([str(source.id)])
    if source.shot_id:
        linked |= (Task.shot_id == source.shot_id) & (Task.prerequisite_stage == source.stage)
    targets = db.scalars(
        select(Task).where(Task.project_id == key, Task.status.not_in(CLOSED), Task.owner_id != actor(db).id, linked)
    ).all()
    if not targets:
        return
    # Reviews can close independent rework tasks in parallel, outside lock_plan.
    # Observe earlier upstream commits before evaluating the last remaining blocker.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"), {"scope": "dependencies:" + key})
    tasks = graph_tasks(db, key)
    prior = SimpleNamespace(
        id=source.id, status=previous, title=source.title, stage=source.stage, shot_id=source.shot_id
    )
    before = Dependencies(prior if t.id == source.id else t for t in tasks)
    after = Dependencies(tasks)
    shots = [t.shot_id for t in targets if t.check_inputs]
    states = input_states(db, key, shots) if shots else {}
    recipients = allowed_ids(db, key, WORK)
    for task in targets:
        if task.owner_id not in recipients:
            continue
        blocked = bool(after.blockers(task, states))
        if blocked == bool(before.blockers(task, states)):
            continue
        label = "依赖变更，任务受阻" if blocked else "前置条件已满足"
        tell(
            db,
            key,
            [task.owner_id],
            f"{actor(db).name} · {label} · {task.title}",
            f"/?project={key}&view=tasks&task={task.id}",
        )


def allowed_ids(db, key, roles):
    return {u.id for u, r in people(db, key) if u.admin or r in roles}


def needs_video(task):
    # A pre-upgrade video task may lack a requirement. Never treat it as a text submission.
    return task.version_id is not None or task.stage == "视频" or task.requirement == "视频"


def owner_roles(task):
    return MAKE if needs_video(task) else WORK


def assignee(db, key, uid, roles):
    # Membership changes and account disablement take a conflicting account lock.
    user = db.get(Account, uid, with_for_update={"read": True}, populate_existing=True)
    if not user or uid not in allowed_ids(db, key, roles):
        if roles == MAKE:
            raise HTTPException(422, "请选择本项目的制作或制片成员")
        raise HTTPException(422, "请选择本项目可工作的成员")
    return user


def record(db, t, action, message="", extra=(), *, delivery=None, skip=(), batch=False):
    user = actor(db)
    event = {
        "at": datetime.now(UTC).isoformat(),
        "by": f"{user.name} · {user.username}",
        "actor_id": str(user.id),
        "owner_id": str(t.owner_id) if t.owner_id else None,
        "action": action,
        "message": message,
    }
    if delivery:
        event.update(delivery_id=str(delivery.id), delivery_number=delivery.number, shot_id=str(delivery.shot_id))
    t.history = [event, *(t.history or [])]
    if batch:
        return  # One summary notification for the batch, per-task history here.
    db.flush()
    url = f"/?project={t.project_id}&view=tasks&task={t.id}"
    recipients = {
        u.id for u, r in people(db, t.project_id) if u.admin or r in MANAGE or u.id == t.owner_id or u.id in extra
    }
    label = "待接手" if not t.owner_id and t.status not in CLOSED else action
    tell(db, t.project_id, recipients.difference(skip), f"{user.name} · {label} · {t.title}", url)


def summary(v):
    return {"id": v.id, "number": v.number, "name": v.name, "review": v.review}


@router.get("")
def dashboard(key: str, db: Database):
    require(db, key)
    project = db.get(Project, key)
    if not project:
        raise HTTPException(404, "项目不存在")
    eps = {
        e.board_id: {
            "id": e.board_id,
            "number": e.number,
            "title": title,
            "archived": e.archived,
            "revision": e.revision,
            "shots": [],
            "scenes": [],
        }
        for e, title in db.execute(
            select(Episode, Board.subtitle).join(Board).where(Episode.project_id == key).order_by(Episode.number)
        )
    }
    inputs = input_states(db, key)
    for scene in db.scalars(select(Scene).where(Scene.board_id.in_(eps)).order_by(Scene.position)):
        eps[scene.board_id]["scenes"].append({"code": scene.code, "title": scene.info["title"]})
    posters = {}
    ready_videos = set()
    for sid, slot, preview, approved, pending in db.execute(
        select(
            MediaVersion.shot_id,
            MediaVersion.slot,
            MediaVersion.preview_id,
            MediaVersion.review,
            MediaVersion.input_check,
        )
        .join(Shot)
        .where(Shot.board_id.in_(eps), ~Shot.archived, MediaVersion.active, MediaVersion.slot.in_(["S", "video"]))
    ):
        if slot == "S":
            posters[sid] = preview
        elif approved == "已通过" and not pending:
            ready_videos.add(sid)
    from .issues import blocked_shots

    ready_videos -= blocked_shots(db, ready_videos)
    codes = {}
    for uid, bid, code, archived, revision, scene, action, required in db.execute(
        select(
            Shot.id,
            Shot.board_id,
            Shot.code,
            Shot.archived,
            Shot.revision,
            Shot.info["场"].as_string(),
            Shot.info["动作"].as_string(),
            Shot.required,
        )
        .where(Shot.board_id.in_(eps.keys()))
        .order_by(Shot.position)
    ):
        codes[uid] = code
        if not archived:
            eps[bid]["shots"].append(
                {
                    "id": uid,
                    "code": code,
                    "shot_revision": revision,
                    "scene": scene,
                    "action": action,
                    "required": required,
                    "poster": posters.get(uid),
                    "ready_video": uid in ready_videos,
                    "inputs": inputs.get(
                        uid, {"status": "未核对", "ready": False, "done": 0, "total": 0, "missing": []}
                    ),
                }
            )
    members = roster(db, key)
    roles = {u["id"]: u["role"] for u in members}
    rows = []
    entries = db.execute(
        select(Task, MediaVersion)
        .outerjoin(MediaVersion, (Task.delivery_id == MediaVersion.id) & (Task.shot_id == MediaVersion.shot_id))
        .where(Task.project_id == key)
        .order_by(Task.updated.desc())
    ).all()
    graph = Dependencies(t for t, v in entries)
    for t, v in entries:
        role = roles.get(t.owner_id)
        rows.append(
            {
                **{c.name: getattr(t, c.name) for c in Task.__table__.columns},
                "code": codes.get(t.shot_id),
                "blockers": graph.blockers(t, inputs),
                "requirement": "视频" if needs_video(t) else "说明",
                "delivery": summary(v) if v and t.shot_id in codes else None,
                "needs_assignment": t.status not in CLOSED and role != ADMIN and role not in owner_roles(t),
            }
        )
    return {
        "title": project.title,
        "archived": project.archived,
        "tasks": rows,
        "members": members,
        "episodes": list(eps.values()),
    }


def get_task(db, key, tid, *, lock=False):
    task = db.get(Task, tid, with_for_update=lock, populate_existing=lock)
    if not task or task.project_id != key:
        raise HTTPException(404, "未找到本项目任务")
    return task


def before_lock(db, key, tid, revision):
    # Validate both reads. A client-supplied future revision must not use a stale owner,
    # requirement or target while another writer is changing the task.
    task = get_task(db, key, tid)
    if task.revision != revision:
        raise HTTPException(409, "内容已在其他窗口更新。请复制未保存的修改，刷新页面后重试。")
    return task


def check_scope(db, key, board_id, shot_id):
    if board_id is not None:
        ep = db.get(Episode, board_id, with_for_update={"read": True})
        if not ep or ep.project_id != key or ep.archived:
            raise HTTPException(422, "请选择本项目有效分集")
    if shot_id:
        shot = db.get(Shot, shot_id, with_for_update={"read": True})
        if not shot or shot.archived or shot.board_id != board_id:
            raise HTTPException(422, "请选择对应分集的镜头")


@router.post("", status_code=201)
@router.put("/{tid}")
def plan(key: str, data: Plan, db: Database, tid: UUID | None = None, revision: int | None = None):
    writable(db, key, MANAGE)
    lock_plan(db, key)
    existing = before_lock(db, key, tid, revision) if tid else None
    values = schedule_values(data, existing)
    requirement = values["requirement"]
    if (values["check_inputs"] or values["prerequisite_stage"]) and not data.shot_id:
        raise HTTPException(422, "参考核对或同镜前置工序需要指定镜头")
    if requirement == "视频" and not data.shot_id:
        raise HTTPException(422, "视频交付任务必须指定分集和镜头")
    user = assignee(db, key, data.owner_id, MAKE if requirement == "视频" else WORK)
    check_scope(db, key, data.board_id, data.shot_id)
    previous = None
    if tid:
        t = guard(get_task(db, key, tid, lock=True), revision)
        if t.version_id or t.status in CLOSED:
            raise HTTPException(409, "该任务不可编辑")
        if t.status == "待验收" and (
            t.stage != data.stage
            or t.requirement != requirement
            or t.board_id != data.board_id
            or t.shot_id != data.shot_id
            or any(
                getattr(t, field) != values[field] for field in ("check_inputs", "prerequisites", "prerequisite_stage")
            )
        ):
            raise HTTPException(409, "请先退回修改，再调整环节、交付要求或镜头")
        previous = t.owner_id
    else:
        t = Task(id=uuid4(), project_id=key)
        db.add(t)
    for k, v in values.items():
        setattr(t, k, v)
    Dependencies(graph_tasks(db, key)).validate()
    record(
        db, t, "更新任务" if tid else "分配任务", f"{user.name} · {user.username} · {t.due or '未定截止日'}", [previous]
    )
    return finish(db, t.id)


def lock_rework(db, affected):
    """Match review writers' lock order: account, episodes, shots, then tasks."""
    boards = {bid for bid, _ in affected}
    shots = {sid for _, sid in affected}
    if not boards:
        return {}, {}
    ep_rows = db.scalars(
        select(Episode).where(Episode.board_id.in_(boards)).order_by(Episode.board_id).with_for_update()
    )
    episodes = {e.board_id: e for e in ep_rows}
    shot_rows = db.scalars(select(Shot).where(Shot.id.in_(shots)).order_by(Shot.board_id, Shot.id).with_for_update())
    return episodes, {s.id: s for s in shot_rows}


def invalidate_rework(db, locked, task, previous):
    if task.version_id:
        episodes, shots = locked
        episodes[task.board_id].revision += 1
        shot = shots[task.shot_id]
        shot.revision += 1
        activity(
            db,
            task.project_id,
            "改派任务" if task.owner_id else "待接手",
            task.shot_id,
            code=shot.code,
            task=str(task.id),
            version=str(task.version_id),
            previous_owner=str(previous) if previous else None,
            owner=str(task.owner_id) if task.owner_id else None,
        )


@router.post("/{tid}/assign")
def assign(key: str, tid: UUID, revision: int, data: Assignment, db: Database):
    writable(db, key, MANAGE)
    t = before_lock(db, key, tid, revision)
    user = assignee(db, key, data.owner_id, owner_roles(t))
    locked = lock_rework(db, [(t.board_id, t.shot_id)] if t.version_id else [])
    t = guard(get_task(db, key, tid, lock=True), revision)
    if t.status in CLOSED:
        raise HTTPException(409, "该任务不可编辑")
    if t.owner_id == user.id:
        raise HTTPException(409, "该成员已是负责人")
    previous = t.owner_id
    t.owner_id = user.id
    invalidate_rework(db, locked, t, previous)
    record(db, t, "改派任务", f"{user.name} · {user.username}", [previous])
    return finish(db, t.id)


def release_assignments(db, uid, project=None, role=None):
    """The caller already holds the account lock. Release only newly ineligible, open work."""
    if role in MAKE:
        return
    query = select(Task).where(Task.owner_id == uid, Task.status.not_in(CLOSED))
    if project:
        query = query.where(Task.project_id == project)
    if role in WORK:
        query = query.where(or_(Task.version_id.is_not(None), Task.stage == "视频", Task.requirement == "视频"))
    affected = query.where(Task.version_id.is_not(None)).with_only_columns(Task.board_id, Task.shot_id)
    locked = lock_rework(db, db.execute(affected).all())
    user = db.get(Account, uid)
    tasks = db.scalars(query.order_by(Task.id).with_for_update().execution_options(populate_existing=True))
    for t in tasks:
        t.owner_id = None
        t.revision += 1
        invalidate_rework(db, locked, t, uid)
        record(db, t, "待接手", f"{user.name} · {user.username}")


def available(task):
    return select(MediaVersion).where(
        MediaVersion.shot_id == task.shot_id, MediaVersion.slot == "video", MediaVersion.review.in_(DELIVERABLE)
    )


@router.get("/{tid}/deliveries")
def deliveries(key: str, tid: UUID, db: Database):
    require(db, key)
    t = get_task(db, key, tid)
    if t.version_id or not t.shot_id or not needs_video(t):
        return []
    check_scope(db, key, t.board_id, t.shot_id)
    return [summary(v) for v in db.scalars(available(t).order_by(MediaVersion.number.desc()))]


def check_delivery(db, task, action, delivery_id):
    if not task.shot_id or not delivery_id:
        raise HTTPException(422, "请选择本镜的视频交付版本")
    check_scope(db, task.project_id, task.board_id, task.shot_id)
    video = db.scalar(available(task).where(MediaVersion.id == delivery_id).with_for_update(read=True))
    if not video:
        raise HTTPException(409, "交付版本不属于本镜或已退回，请重新选择")
    if action == "验收通过" and (video.review != "已通过" or video.input_check):
        raise HTTPException(409, "请先审核通过交付视频，再验收任务")
    if action == "验收通过":
        from .issues import blocked_shots

        if blocked_shots(db, [task.shot_id]):
            raise HTTPException(409, "本镜仍有阻塞问题，请逐项复核或说明豁免理由")
    return video


@router.post("/{tid}/actions")
def transition(key: str, tid: UUID, revision: int, data: Step, db: Database):
    role = writable(db, key, WORK)
    lock_plan(db, key)
    task = before_lock(db, key, tid, revision)
    if task.version_id:
        raise HTTPException(409, "视频返工请在回片审核页处理")
    action = data.action
    if role not in (ADMIN, "制片") and (task.owner_id != actor(db).id or action not in ("开始制作", "提交验收")):
        raise HTTPException(403, "只有负责人可执行任务，验收和调整由制片负责")
    if data.delivery_id and (not needs_video(task) or action != "提交验收"):
        raise HTTPException(422, "仅视频任务提交验收时可绑定版本")
    # Closed tasks are excluded from release_assignments. Serialize reopening
    # with removal of the old owner before deciding whether to restore them.
    if action == "重新打开" and task.owner_id:
        db.get(Account, task.owner_id, with_for_update={"read": True}, populate_existing=True)
    if action in ("开始制作", "提交验收", "验收通过"):
        ensure_ready(db, task)
    # Hold the delivery before the task, as a simultaneous return updates both in this order.
    video = None
    if needs_video(task) and action in ("提交验收", "验收通过"):
        video = check_delivery(db, task, action, data.delivery_id if action == "提交验收" else task.delivery_id)
    task = guard(get_task(db, key, tid, lock=True), revision)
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
    if action == "取消任务" and not data.message:
        raise HTTPException(422, "请填写取消原因")
    if action in ("开始制作", "提交验收", "验收通过") and task.owner_id not in allowed_ids(db, key, owner_roles(task)):
        raise HTTPException(409, "请先接手或改派任务")
    if action == "重新打开" and task.owner_id not in allowed_ids(db, key, owner_roles(task)):
        task.owner_id = None
    previous_status = task.status
    task.status = target
    if action == "重新打开":
        Dependencies(graph_tasks(db, key)).validate()
    if action == "提交验收":
        task.delivery_id = data.delivery_id
    elif action in ("退回修改", "重新打开"):
        task.delivery_id = None
    record(db, task, action, data.message, delivery=video)
    notify_dependents(db, task, previous_status)
    return finish(db, tid)


def video_url(key, video):
    return f"/?project={key}&view=reviews&shot={video.shot_id}&version={video.id}"


def submitted(db, key, shot, video):
    user = actor(db)
    recipients = allowed_ids(db, key, CHECK)
    if video.replaces:
        t = db.scalar(select(Task).where(Task.version_id == video.replaces).with_for_update())
        if t:
            if t.owner_id != user.id:
                require(db, key, MANAGE)
            if not t.owner_id:
                t.owner_id = user.id
            t.version_id = video.id
            t.status = "待验收"
            t.revision += 1
            record(db, t, "重交复审", video.note, delivery=video, skip=recipients)
    tell(
        db,
        key,
        recipients,
        f"{user.name} 提交 {shot.code} · V{video.number} {video.review}",
        video_url(key, video),
    )


def reviewed(db, key, shot, video, data):
    user = actor(db)
    action = data.action
    if action == "退回返工":
        # The ordinary task retains the submission in its history. A later rework take
        # cannot silently replace that choice or complete it without a fresh submission.
        pending = db.scalars(
            select(Task)
            .where(Task.delivery_id == video.id, Task.status == "待验收")
            .order_by(Task.id)
            .with_for_update()
        )
        for t in pending:
            t.revision += 1
            t.status = "进行中"
            t.delivery_id = None
            record(db, t, "交付件退回", data.message, delivery=video, skip=[video.uploader_id])
    task = db.scalar(select(Task).where(Task.version_id == video.id).with_for_update())
    old = task.owner_id if task else None
    previous_status = task.status if task else None
    if action == "开始返工":
        require(db, key, MAKE if not old or old == user.id else MANAGE)
    skip = [video.uploader_id]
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
        if action == "开始返工":
            task.owner_id = old or user.id
        else:
            uid = old if action == "更新返工" and "owner_id" not in data.model_fields_set else data.owner_id
            if uid and uid not in allowed_ids(db, key, MAKE):
                raise HTTPException(422, "请选择本项目的制作或制片成员")
            task.owner_id = uid
            task.priority = data.priority
            if data.message:
                task.details = data.message
        data.priority = task.priority
        task.status = "进行中" if video.review == "返工中" else "待开始"
        if task.owner_id:
            assignee = next(u for u, _ in people(db, key) if u.id == task.owner_id)
            data.owner = f"{assignee.name} · {assignee.username}"
        record(db, task, action, data.message, [old], delivery=video, skip=skip)
    elif task and action in ("撤回返工", "通过", "通过并采用") and task.status not in CLOSED:
        task.status = "已取消" if action == "撤回返工" else "已完成"
        task.revision += 1
        record(db, task, action, data.message, delivery=video, skip=skip)
    if task and previous_status != task.status:
        notify_dependents(db, task, previous_status)
    tell(
        db,
        key,
        [video.uploader_id],
        f"{user.name} · {shot.code} V{video.number} · {action} {data.message[:80]}",
        video_url(key, video),
    )
