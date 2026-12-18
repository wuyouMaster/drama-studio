"""Personal queue and production counts. Status comes from live work, never a second progress ledger."""

from collections import defaultdict
from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import case, cast, func, select
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH
from sqlalchemy.orm import defer

from . import inputs, issues, releases, tasks
from .access import ADMIN, CHECK, MAKE, MANAGE, Database, actor, permissions, require
from .feedback import solo_admin
from .models import Account, Board, Episode, MediaVersion, Member, Notice, Project, ReviewEvent, Shot, Task
from .origins import snapshot

router = APIRouter(prefix="/api/v1")


@router.get("/desk")
def workbench(db: Database, project: str | None = None):
    me = actor(db)
    roles = permissions(db, me)
    q = select(Project).where(~Project.archived)
    if project:
        require(db, project)
        q = q.where(Project.id == project)
    if not me.admin:
        q = q.where(Project.id.in_(roles))
    projects = {p.id: p.title for p in db.scalars(q.order_by(Project.title))}
    if project and project not in projects:
        raise HTTPException(409, "项目不可用或已归档")
    members = defaultdict(list)
    names = defaultdict(dict)
    users = (
        select(Account.id, Account.name, Account.temporary, Account.admin, Member.project_id, Member.role)
        .outerjoin(Member)
        .where(Account.enabled, Account.admin | Member.project_id.in_(projects))
    )
    for uid, name, temporary, admin, key, role in db.execute(users):
        for pid in projects if admin else [key]:
            members[pid].append({"id": uid, "name": name, "role": ADMIN if admin else role, "temporary": temporary})
            if admin or role in MAKE:
                names[pid][str(uid)] = name
    independent = {key: not solo_admin(db, members[key]) for key in projects}
    roster = {key: {m["id"]: m for m in members[key]} for key in projects}
    review_projects = {key for key in projects if me.admin or roles[key] in CHECK}
    manage_projects = {key for key in projects if me.admin or roles[key] in MANAGE}
    episodes = db.execute(
        select(Episode.board_id, Episode.project_id, Episode.number, Board.subtitle)
        .join(Board, Episode.board_id == Board.id)
        .where(Episode.project_id.in_(projects), ~Episode.archived)
        .order_by(Episode.project_id, Episode.number)
    )
    rows = db.execute(
        select(
            Shot.id,
            Shot.code,
            Shot.board_id,
            Shot.revision,
            Shot.required,
            Shot.input_plan,
            Episode.project_id,
            Episode.number,
        )
        .join(Episode, Episode.board_id == Shot.board_id)
        .where(Episode.project_id.in_(projects), ~Episode.archived, ~Shot.archived)
        .order_by(Episode.project_id, Episode.number, Shot.position)
    )
    shots = {}
    states = {}
    references = []
    for uid, code, bid, rev, required, plan, pid, number in rows:
        state = inputs._state(plan, names[pid])
        states[uid] = state
        shots[uid] = {
            "id": uid,
            "board": bid,
            "project": pid,
            "episode": number,
            "code": code,
            "shot_revision": rev,
            "required": required,
            "ready": False,
            "input_status": state["status"],
        }
        if not state["ready"]:
            for item in plan.get("items", []):
                if item["owner_id"] == str(me.id) and (not item.get("selected") or item.get("pending")):
                    references.append({"shot_id": uid, "name": item["name"], "status": state["status"]})
    blocked = issues.blocked_shots(db, shots)
    reviews = []
    videos = db.execute(
        select(
            MediaVersion.id,
            MediaVersion.shot_id,
            MediaVersion.number,
            MediaVersion.review,
            MediaVersion.input_check,
            MediaVersion.active,
            MediaVersion.uploader_id,
            MediaVersion.created,
        )
        .join(Shot)
        .join(Episode, Episode.board_id == Shot.board_id)
        .where(
            Episode.project_id.in_(projects),
            ~Shot.archived,
            ~Episode.archived,
            MediaVersion.slot == "video",
            MediaVersion.active | MediaVersion.review.in_(["待审核", "待复审"]),
        )
        .order_by(MediaVersion.created)
    )
    for vid, sid, num, status, pending, active, owner, created in videos:
        if sid not in shots:
            continue
        row = shots[sid]
        pid = row["project"]
        if active and status == "已通过" and not pending and sid not in blocked:
            row["ready"] = True
        if status in ("待审核", "待复审") and (pid in review_projects or owner == me.id):
            reviews.append(
                {
                    "shot_id": sid,
                    "id": vid,
                    "number": num,
                    "status": status,
                    "input_check": pending,
                    "can_review": pid in review_projects and not (owner == me.id and independent[pid]),
                    "created": created,
                    "mine": owner == me.id,
                }
            )
    # History is newest first. Assignment and metadata edits do not clear a
    # return. Only the latest transition into production determines this flag.
    transition = func.jsonb_path_query_first(
        Task.history,
        cast('$[*].action ? (@ == "退回修改" || @ == "交付件退回" || @ == "开始制作" || @ == "重新打开")', JSONPATH),
        type_=JSONB,
    )
    entries = db.execute(
        select(Task, case((Task.status == "进行中", transition)))
        .options(defer(Task.history), defer(Task.details))
        .where(Task.project_id.in_(projects))
        .order_by(Task.due.asc().nulls_last(), Task.updated.desc())
    ).all()
    graph = tasks.Dependencies(t for t, _ in entries)
    active = []
    for task, latest in entries:
        if task.status == "已取消":
            continue
        pid = task.project_id
        owner = roster[pid].get(task.owner_id)
        eligible = owner is not None and (owner["role"] == ADMIN or owner["role"] in tasks.owner_roles(task))
        needs = task.status not in tasks.CLOSED and not eligible
        blockers = graph.blockers(task, states)
        if task.shot_id and task.shot_id not in shots and task.status not in tasks.CLOSED:
            blockers.append("镜头已移出或归档")
        active.append(
            {
                "id": task.id,
                "returned": latest in ("退回修改", "交付件退回"),
                "owner_name": owner["name"] if eligible else None,
                "project": pid,
                "board": task.board_id,
                "shot_id": task.shot_id,
                "title": task.title,
                "status": task.status,
                "priority": task.priority,
                "stage": task.stage,
                "due": task.due,
                "start_date": task.start_date,
                "mine": task.owner_id == me.id,
                "needs_assignment": needs,
                "blockers": blockers,
                "delivery": task.delivery_id,
                "rework": task.version_id,
                "video": tasks.needs_video(task),
            }
        )
    notices = db.scalars(
        select(Notice)
        .where(Notice.account_id == me.id, Notice.project_id.in_(projects))
        .order_by(Notice.seen, Notice.id.desc())
        .limit(50)
    )
    released = releases.delivery_progress(db, projects)
    required = [s for s in shots.values() if s["required"]]
    return {
        "projects": projects,
        "episodes": [
            {
                "board": bid,
                "project": pid,
                "number": number,
                "name": name,
                "delivery": released.get(bid, {"done": 0, "total": 0}),
            }
            for bid, pid, number, name in episodes
        ],
        "manage": sorted(manage_projects),
        "tasks": active,
        "shots": list(shots.values()),
        "reviews": reviews,
        "references": references,
        "progress": {
            "work": {"done": sum(t["status"] == "已完成" for t in active), "total": len(active)},
            "picture": {"done": sum(s["ready"] for s in required), "total": len(required)},
            "delivery": {field: sum(item[field] for item in released.values()) for field in ("done", "total")},
        },
        "notices": [
            {"id": n.id, "project": n.project_id, "url": n.url, "body": n.body, "seen": n.seen, "created": n.created}
            for n in notices
        ],
    }


@router.get("/projects/{key}/shots/{sid}/brief")
def brief(key: str, sid: UUID, db: Database, version: UUID | None = None):
    require(db, key)
    shot = db.scalar(
        select(Shot).join(Episode, Episode.board_id == Shot.board_id).where(Shot.id == sid, Episode.project_id == key)
    )
    if not shot:
        raise HTTPException(404, "未找到本项目的有效镜头")
    old = None
    if version:
        video = db.get(MediaVersion, version)
        if not video or video.shot_id != sid:
            raise HTTPException(404, "未找到对应的回片版本")
        old = video.origin
    notes = db.execute(
        select(ReviewEvent, MediaVersion.number)
        .join(MediaVersion, ReviewEvent.version_id == MediaVersion.id)
        .where(MediaVersion.shot_id == sid, ReviewEvent.message != "")
        .order_by(ReviewEvent.id.desc())
        .limit(8)
    )
    return {
        "current": snapshot(shot),
        "origin": old,
        "notes": [
            {"action": ev.action, "message": ev.message, "number": num, "version": ev.version_id, "time_ms": ev.time_ms}
            for ev, num in notes
        ],
    }
