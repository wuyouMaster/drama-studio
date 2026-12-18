"""Producer scheduling. Preview and confirmation use the same server-computed scope."""

import json
import re
from collections import deque
from hashlib import sha256
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import select

from .access import MAKE, MANAGE, WORK, Database, activity, actor, tell
from .models import Episode, ProductionEvent, Scene, Shot, Task
from .studio import Code, FormData, SceneData, ShotData, Title, finish
from .tasks import (
    Dependencies,
    Schedule,
    allowed_ids,
    assignee,
    graph_tasks,
    input_states,
    lock_plan,
    record,
    schedule_values,
    writable,
)

router = APIRouter(prefix="/api/v1/projects/{key}/planning")
LIMIT = 300


class Batch(FormData):
    preview: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")
    request_id: UUID | None = None


class Numbering(Batch):
    board_id: str
    scene: Code
    scene_title: Title | None = None
    first: Code
    count: int = Field(ge=1, le=LIMIT)
    step: int = Field(default=10, ge=1, le=999999)
    frames: int = Field(default=120, ge=1, le=86400)
    required: bool = True
    skip_existing: bool = False


class Scope(FormData):
    shot_ids: list[UUID] = Field(min_length=1, max_length=LIMIT)


class Dispatch(Batch, Scope, Schedule):
    pass


class Required(Scope):
    required: bool


def digest(*items):
    return sha256(json.dumps(items, sort_keys=True, default=str).encode()).hexdigest()


def payload(data):
    body = data.model_dump(mode="json", exclude={"request_id", "preview"})
    if isinstance(data, Dispatch) and "check_inputs" not in data.model_fields_set:
        body["check_inputs"] = data.stage == "视频" or data.requirement == "视频"
    return body


def start(db, key, data, action):
    writable(db, key, MANAGE)
    if bool(data.preview) != bool(data.request_id):
        raise HTTPException(422, "确认批次时请同时提交预览和请求编号")
    if not data.request_id:
        return
    lock_plan(db, key)
    event = db.scalar(
        select(ProductionEvent).where(
            ProductionEvent.project_id == key,
            ProductionEvent.actor_id == actor(db).id,
            ProductionEvent.target == f"batch:{data.request_id}",
        )
    )
    if event:
        if event.action != action or event.details["digest"] != digest(payload(data), data.preview):
            raise HTTPException(409, "此批次编号已用于其他内容")
        return event.details["result"]


def preview(data, result, versions):
    body = payload(data)
    body.pop("skip_existing", None)  # The decision to skip is made after seeing the conflicts.
    result["preview"] = digest(body, result, versions)
    if data.preview and data.preview != result["preview"]:
        raise HTTPException(409, "排产范围或依赖已变化，请重新预览")


def complete(db, key, data, action, result):
    # Persist the receipt and changes atomically. Keep raw notes and request bodies out of the audit log.
    activity(
        db,
        key,
        action,
        f"batch:{data.request_id}",
        digest=digest(payload(data), data.preview),
        result=result,
        count=result["created"],
    )
    db.commit()
    return result


def numbers(data):
    match = re.fullmatch(r"(.*?)([0-9]+)", data.first)
    if not match:
        raise HTTPException(422, "起始镜号请以数字结尾")
    prefix, digits = match.groups()
    codes = [prefix + str(int(digits) + i * data.step).zfill(len(digits)) for i in range(data.count)]
    if len(codes[-1]) > 32:
        raise HTTPException(422, "生成的镜号超过 32 个字符")
    return prefix, codes


def insert_shots(db, ep, scenes, existing, data, prefix, rows):
    # Build one ordered list. Preserve manual ordering of every existing shot, including archived ones.
    if data.scene not in scenes:
        position = max((s.position for s in scenes.values()), default=0) + 1
        scene = Scene(
            board_id=ep.board_id,
            code=data.scene,
            position=position,
            info={"k": data.scene, **SceneData(title=data.scene_title).model_dump()},
        )
        db.add(scene)
        scenes[scene.code] = scene
    scene_position = scenes[data.scene].position
    prefix_digits = re.compile(re.escape(prefix) + r"([0-9]+)")
    pending = deque()
    for row in rows:
        if row["existing"]:
            continue
        code = row["code"]
        shot = Shot(
            id=uuid4(),
            board_id=ep.board_id,
            code=code,
            required=data.required,
            info={
                **ShotData(场=data.scene, 镜号=code, 净帧=data.frames, 动作="").model_dump(exclude={"场次"}),
                "frames": None,
                "首尾图": "待出图",
                "source": code,
                "工作流": None,
                "对白区间": "",
            },
        )
        pending.append((int(code[len(prefix) :]), shot))
        row["id"] = str(shot.id)
        db.add(shot)
    # Merge once instead of rescanning the episode for every code. Any manual
    # reordering of existing shots remains intact, including other prefixes.
    ordered = []
    for other in existing:
        scene_code = other.info["场"]
        if pending and scenes[scene_code].position > scene_position:
            ordered.extend(item for _, item in pending)
            pending.clear()
        if pending and scene_code == data.scene and (match := prefix_digits.fullmatch(other.code)):
            number = int(match.group(1))
            while pending and pending[0][0] < number:
                ordered.append(pending.popleft()[1])
        ordered.append(other)
    ordered.extend(item for _, item in pending)
    for position, shot in enumerate(ordered):
        if shot.position != position:
            shot.position = position
    ep.revision += 1


@router.post("/shots")
def number_shots(key: str, data: Numbering, db: Database):
    action = "批量建镜"
    if result := start(db, key, data, action):
        return result
    prefix, codes = numbers(data)
    ep = db.get(Episode, data.board_id, with_for_update=bool(data.request_id))
    if not ep or ep.project_id != key or ep.archived:
        raise HTTPException(422, "请选择本项目有效分集")
    scenes = {s.code: s for s in db.scalars(select(Scene).where(Scene.board_id == ep.board_id))}
    if data.scene in scenes and data.scene_title and scenes[data.scene].info["title"] != data.scene_title:
        raise HTTPException(409, "场号已使用，请选用已有场次或更换场号")
    if data.scene not in scenes and not data.scene_title:
        raise HTTPException(422, "请填写新场次名称")
    existing = db.scalars(select(Shot).where(Shot.board_id == ep.board_id).order_by(Shot.position)).all()
    ids = {s.code: str(s.id) for s in existing}
    rows = [{"code": code, "id": ids.get(code), "existing": code in ids} for code in codes]
    conflicts = sum(row["existing"] for row in rows)
    result = {"rows": rows, "existing": conflicts, "created": len(rows) - conflicts}
    preview(data, result, ep.revision)
    if not data.request_id:
        return result
    if conflicts and not data.skip_existing:
        raise HTTPException(409, "镜号已存在，请确认跳过冲突镜头")
    if result["created"]:
        insert_shots(db, ep, scenes, existing, data, prefix, rows)
    return complete(db, key, data, action, result)


def scoped_shots(db, key, ids, lock):
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "选中镜头不能重复")
    query = (
        select(Shot)
        .join(Episode, Shot.board_id == Episode.board_id)
        .where(Episode.project_id == key, ~Episode.archived, ~Shot.archived, Shot.id.in_(ids))
        .order_by(Shot.board_id, Shot.id)
    )
    if lock:
        # Stabilize shot scope in the same episode-before-shot order as all other writers.
        db.scalars(
            select(Episode)
            .where(
                Episode.project_id == key,
                Episode.board_id.in_(select(Shot.board_id).where(Shot.id.in_(ids))),
            )
            .order_by(Episode.board_id)
            .with_for_update(read=True)
        ).all()
        query = query.with_for_update(of=Shot, read=True)
    shots = {s.id: s for s in db.scalars(query)}
    if len(shots) != len(ids):
        raise HTTPException(409, "部分镜头已移出、归档或不属于本项目，请重新选择")
    return [shots[uid] for uid in ids]


@router.post("/tasks")
def dispatch(key: str, data: Dispatch, db: Database):
    action = "批量派工"
    if result := start(db, key, data, action):
        return result
    values = schedule_values(data)
    for field in ("request_id", "preview", "shot_ids"):
        values.pop(field)
    values["check_inputs"] = payload(data)["check_inputs"]
    video = values["requirement"] == "视频"
    owner = assignee(db, key, data.owner_id, MAKE if video else WORK)
    shots = scoped_shots(db, key, data.shot_ids, bool(data.request_id))
    states = input_states(db, key, data.shot_ids) if values["check_inputs"] else {}
    tasks = graph_tasks(db, key)
    existing = {(t.shot_id, t.stage): t for t in tasks if t.status != "已取消"}
    create = {
        s.id: Task(
            id=uuid4(),
            project_id=key,
            board_id=s.board_id,
            shot_id=s.id,
            title=f"{s.code} · {data.stage}",
            status="待开始",
            **values,
        )
        for s in shots
        if (s.id, data.stage) not in existing
    }
    graph = Dependencies([*tasks, *create.values()])
    graph.validate()
    rows = []
    for shot in shots:
        current = existing.get((shot.id, data.stage))
        rows.append(
            {
                "id": str(shot.id),
                "code": shot.code,
                "existing": bool(current),
                "task_id": str(current.id) if current else None,
                "blockers": [] if current else graph.blockers(create[shot.id], states),
            }
        )
    blocked = sum(bool(row["blockers"]) for row in rows)
    result = {
        "rows": rows,
        "ready": len(create) - blocked,
        "blocked": blocked,
        "existing": len(rows) - len(create),
        "created": len(create),
    }
    preview(data, result, [s.revision for s in shots])
    if not data.request_id:
        return result
    for shot, row in zip(shots, rows):
        if task := create.get(shot.id):
            db.add(task)
            row["task_id"] = str(task.id)
            record(db, task, action, f"{owner.name} · {owner.username} · {task.due or '未定截止日'}", batch=True)
    if create:
        tell(
            db,
            key,
            allowed_ids(db, key, MANAGE) | {owner.id},
            f"{actor(db).name} · {action} · {data.stage} × {len(create)}",
            f"/?project={key}&view=tasks",
        )
    return complete(db, key, data, action, result)


@router.put("/required")
def set_required(key: str, data: Required, db: Database):
    writable(db, key, MANAGE)
    lock_plan(db, key)
    shots = scoped_shots(db, key, data.shot_ids, True)
    count = 0
    for shot in shots:
        if shot.required != data.required:
            shot.required = data.required
            count += 1
            activity(db, key, "设为必交" if data.required else "移出必交", shot.id, code=shot.code)
    return finish(db, key, updated=count)
