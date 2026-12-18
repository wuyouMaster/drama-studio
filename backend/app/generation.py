"""Human decisions for pricing, selecting and delivering generation tasks."""

import secrets
from datetime import timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import Field
from sqlalchemy import select
from starlette.datastructures import UploadFile

from . import generator, genledger, genrun, media, origins, storage
from .access import ADMIN, CHECK, MAKE, MANAGE, WORK, Database, activity, actor, require
from .genrun import PRE, now, transition
from .models import Episode, Project, Shot
from .models import Generation as Job
from .studio import FormData, lock_target

router = APIRouter(prefix="/api/v1/projects/{key}/generation", tags=["生成任务"])


class Draft(FormData):
    request_id: UUID
    shot_id: UUID
    revision: int
    unit: genledger.Unit
    seconds: int = Field(strict=True, ge=2, le=10)
    prompt: str = Field(min_length=1, max_length=2000)
    dialogue: str = Field(default="", max_length=1000)


class Selection(FormData):
    request_id: UUID
    revision: int
    unit: genledger.Unit
    reason: str = Field(default="", max_length=500)


class Retry(FormData):
    request_id: UUID
    revision: int


class Approval(FormData):
    id: UUID
    revision: int


class Batch(FormData):
    jobs: list[Approval] = Field(min_length=1, max_length=3)


class Decision(FormData):
    revision: int
    reason: str = Field(default="", max_length=500)
    actual: int | None = Field(default=None, strict=True, ge=0, le=10**12)
    external_id: str = Field(default="", pattern=r"^[A-Za-z0-9_.:-]{0,128}$")


def project(db, key, roles, write=True):
    role = require(db, key, roles)
    p = db.get(Project, key, with_for_update={"read": True} if write else None)
    if not p:
        raise HTTPException(404, "未找到项目")
    if write and p.archived:
        raise HTTPException(409, "请先恢复项目")
    return p, role


def job(db, key, uid, write=True):
    j = db.get(Job, uid, with_for_update=write)
    if not j or j.project_id != key:
        raise HTTPException(404, "未找到生成任务")
    return j


def expect(ok):
    if not ok:
        raise HTTPException(409, "任务状态已有变化，请刷新后重试")


def target(db, key, uid):
    row = db.execute(
        select(Shot, Episode)
        .join(Episode, Shot.board_id == Episode.board_id)
        .where(Shot.id == uid, Episode.project_id == key, ~Shot.archived, ~Episode.archived)
        .with_for_update(read=True)
    ).first()
    if not row:
        raise HTTPException(409, "未找到可用镜头")
    return row


def executor(p):
    cfg = generator.describe()
    if p.is_demo and cfg["mode"] != "local":
        cfg["enabled"] = False
    return cfg


def display(j, current):
    return dict(
        **{
            k: j.config[k]
            for k in (
                "code",
                "episode",
                "prompt",
                "dialogue",
                "seed",
                "seconds",
                "creator",
                "approver",
                "executor",
                "mode",
            )
        },
        id=j.id,
        group=j.series,
        shot_id=j.shot_id,
        stage=j.stage,
        index=j.choice,
        request_id=j.id,
        submission_id=j.request_id,
        external_id=j.external_id or "",
        unit=j.unit,
        quote=j.quote,
        actual=j.actual,
        revision=j.revision,
        state=j.state,
        detail=j.detail,
        created=j.created,
        expires=j.expires,
        token_active=bool(j.token_hash and j.expires and j.expires > now()),
        changed=j.inputs["fingerprint"] != current,
        parent_id=j.parent_id,
        retry_of=j.retry_of,
        fingerprint=j.fingerprint,
        checksum=j.checksum,
        version_id=j.version_id,
        history=j.history,
        refs=[r["name"] + " V" + str(r["number"]) for r in j.inputs["references"]],
    )


@router.get("")
def dashboard(key: str, db: Database):
    p, role = project(db, key, WORK, False)
    rows = db.execute(
        select(Shot, Episode.number)
        .join(Episode, Shot.board_id == Episode.board_id)
        .where(Episode.project_id == key, ~Shot.archived, ~Episode.archived)
        .order_by(Episode.number, Shot.position)
    )
    shots = []
    current = {}
    for shot, number in rows:
        snap = origins.snapshot(shot)
        info = shot.info
        current[shot.id] = snap["fingerprint"]
        shots.append(
            {
                "id": shot.id,
                "episode": number,
                "board": shot.board_id,
                "code": shot.code,
                "revision": shot.revision,
                "scene": info.get("场", ""),
                "action": info.get("动作", ""),
                "dialogue": info.get("台词", ""),
                "prompt": info.get("H3提示") or info.get("动作", ""),
                "seconds": max(2, min(10, round(info.get("净帧", 72) / 24))),
                "inputs": snap["status"],
                "refs": [r["name"] + " V" + str(r["number"]) for r in snap["references"]],
            }
        )
    jobs = db.scalars(select(Job).where(Job.project_id == key).order_by(Job.created.desc(), Job.choice))
    cfg = executor(p)
    cfg.pop("identity")
    return {
        "title": p.title,
        "archived": p.archived,
        "executor": cfg,
        "shots": shots,
        "make": role == ADMIN or role in MAKE,
        "manage": role == ADMIN or role in MANAGE,
        "check": role == ADMIN or role in CHECK,
        "jobs": [display(j, current.get(j.shot_id)) for j in jobs],
    }


@router.get("/{uid}/video")
def preview(key: str, uid: UUID, db: Database):
    project(db, key, WORK, False)
    j = job(db, key, uid, False)
    if not j.checksum or not genrun.path(uid).is_file():
        raise HTTPException(404, "未找到生成结果")
    return FileResponse(genrun.path(uid), media_type="video/mp4")


def origin(db, j, shot, reason):
    snap = origins.snapshot(shot)
    if snap["status"] in ("缺参考", "待复核"):
        raise HTTPException(409, "请先核对镜头的参考依赖")
    if j.inputs and snap["fingerprint"] != j.inputs["fingerprint"] and not reason:
        raise HTTPException(409, "制作输入已变更，请填写复核说明")
    j.inputs = snap
    j.config = {**j.config, "code": shot.code}
    parent = db.get(Job, j.parent_id) if j.parent_id else None
    j.fingerprint = origins.digest(
        [
            snap["fingerprint"],
            j.config["prompt"],
            j.config["dialogue"],
            j.config["seconds"],
            j.config["seed"],
            j.stage,
            j.parent_id,
            parent.checksum if parent else None,
            j.unit,
            j.provider,
        ]
    )


def pricing(db, j, p, shot, reason, action):
    cfg = executor(p)
    j.provider = cfg["identity"]
    j.config = {**j.config, "executor": cfg["name"], "mode": cfg["mode"]}
    origin(db, j, shot, reason)
    j.quote = generator.quote(genrun.spec(j)) if cfg["enabled"] else None
    transition(j, "待报价" if j.quote is None else "待审批", actor(db).name, action, reason)


def create(db, key, action, data, uid=None):
    p, _ = project(db, key, CHECK if action == "选为精制" else MAKE)
    user = actor(db)
    signature = origins.digest([action, uid, data.model_dump(mode="json")])
    genrun.lock(db, (key, user.id, data.request_id))
    old = db.scalars(
        select(Job)
        .where(Job.project_id == key, Job.creator_id == user.id, Job.request_id == data.request_id)
        .order_by(Job.choice)
    ).all()
    if old:
        if old[0].request_hash != signature:
            raise HTTPException(409, "请求编号已用于其他内容")
        return {"id": old[0].id, "ids": [row.id for row in old]}
    src = job(db, key, uid) if uid else None
    shot, ep = target(db, key, src.shot_id if src else data.shot_id)
    expect(data.revision == (src.revision if src else shot.revision))
    retry = isinstance(data, Retry)
    selection = isinstance(data, Selection)
    if retry:
        expect(src.state == "失败")
        if db.scalar(select(Job.id).where(Job.retry_of == uid)):
            raise HTTPException(409, "该任务已补做")
    if selection:
        expect(src.state == "成功" and src.stage == "draft" and src.checksum)
    stage = src.stage if retry else "final" if selection else "draft"
    group = src.series if src else uuid4()
    if stage == "final":
        genrun.lock(db, group)
        if db.scalar(
            select(Job.id).where(
                Job.series == group, Job.stage == "final", Job.state.not_in(["失败", "已驳回", "已取消"])
            )
        ):
            raise HTTPException(409, "本批次已有精制任务")
    ids = []
    for index in [src.choice] if src else [1, 2, 3]:
        config = (
            src.config
            if src
            else {
                "prompt": data.prompt,
                "dialogue": data.dialogue,
                "seconds": data.seconds,
                "seed": secrets.randbelow(2**31),
                "parent_external_id": None,
            }
        )
        config = {**config, "creator": user.name, "approver": "", "episode": ep.number, "selection": selection}
        if selection:
            config["parent_external_id"] = src.external_id
        j = Job(
            id=uuid4(),
            project_id=key,
            creator_id=user.id,
            shot_id=shot.id,
            choice=index,
            series=group,
            stage=stage,
            parent_id=src.parent_id if retry else uid,
            retry_of=uid if retry else None,
            config=config,
            inputs=src.inputs if src else {},
            request_id=data.request_id,
            request_hash=signature,
            unit=src.unit if retry else data.unit,
        )
        pricing(db, j, p, shot, data.reason if selection else "", action)
        db.add(j)
        ids.append(j.id)
    activity(db, key, action, shot.id, jobs=list(map(str, ids)))
    db.commit()
    return {"id": ids[0], "ids": ids}


@router.post("/drafts", status_code=201)
def drafts(key: str, data: Draft, db: Database):
    return create(db, key, "预估三版费用", data)


@router.post("/{uid}/refine", status_code=201)
def refine(key: str, uid: UUID, data: Selection, db: Database):
    return create(db, key, "选为精制", data, uid)


@router.post("/{uid}/retry", status_code=201)
def retry(key: str, uid: UUID, data: Retry, db: Database):
    return create(db, key, "单项补做", data, uid)


@router.post("/approve")
def approve(key: str, data: Batch, db: Database):
    p, _ = project(db, key, MANAGE)
    cfg = executor(p)
    changes = []
    selected = []
    for row in sorted(data.jobs, key=lambda r: r.id):
        j = job(db, key, row.id)
        expect(j.revision == row.revision and j.state == "待审批" and j.quote is not None)
        selected.append(j)
    if len({x.id for x in selected}) != len(selected) or len({(x.unit, x.series, x.stage) for x in selected}) != 1:
        raise HTTPException(422, "请勾选同一批次、同一单位的任务")
    for j in selected:
        shot, _ = target(db, key, j.shot_id)
        if j.inputs["fingerprint"] != origins.snapshot(shot)["fingerprint"]:
            transition(j, "待复核", "系统", "暂停提交", "制作输入已变更")
            changes.append(j.id)
        elif not genrun.available(j, cfg):
            transition(j, "待复核", "系统", "暂停提交", "执行器或报价已变更")
            changes.append(j.id)
        else:
            amount = generator.quote(genrun.spec(j))
            if amount != j.quote:
                j.quote = amount
                transition(j, "待报价" if amount is None else "待审批", "系统", "重新报价", "执行器或报价已变更")
                changes.append(j.id)
    if changes:
        db.commit()
        raise HTTPException(409, "制作输入、执行器或报价已变更，请重新确认")
    user = actor(db)
    stamp = now()
    for j in selected:
        genledger.reserve(db, key, j.id, j.unit, j.quote, user.id)
        transition(j, "排队中", user.name, "批准并执行")
        j.config = {**j.config, "approver": user.name}
        j.approver_id = user.id
        j.expires = stamp + timedelta(minutes=30)
        j.wake = stamp
        activity(db, key, "批准并执行", j.id, unit=j.unit, quote=j.quote, fingerprint=j.fingerprint)
    db.commit()
    return {"count": len(selected)}


def deliver(db, key, j):
    expect(j.stage == "final" and j.state == "成功" and j.checksum)
    src = genrun.path(j.id)
    if not src.is_file() or genrun.checksum(src) != j.checksum:
        raise HTTPException(409, "文件摘要不符")
    shot = db.get(Shot, j.shot_id)
    ep, shot = lock_target(db, shot.board_id, j.shot_id, None, shot.revision)
    expect(ep.project_id == key)
    with storage.media_transaction(db) as cleanup, src.open("rb") as f:
        file = UploadFile(f, size=src.stat().st_size, filename=f"{shot.code}-{str(j.id)[:8]}.mp4")
        v = media.add_version(
            db, ep, shot, "video", file, j.config["executor"], cleanup, prepared=j.inputs, job=j.external_id
        )
        v.origin = {
            **v.origin,
            "source": "AI",
            "generation_id": str(j.id),
            "executor": j.config["executor"],
            "requested_by": str(j.creator_id),
            "approved_by": str(j.approver_id),
            "input_digest": j.fingerprint,
            "candidate_id": str(j.parent_id),
            "checksum": j.checksum,
        }
        j.version_id = v.id
        transition(j, "成功", actor(db).name, "提交回片审核")
        activity(db, key, "提交回片审核", j.id, version=str(v.id))
        return {"version_id": v.id}


def query(db, j, cfg):
    expect(j.state in {"待核账", "生成中", "取回失败"} and genrun.available(j, cfg) and cfg["lookup"])
    try:
        receipt = generator.lookup(genrun.spec(j))
    except generator.GeneratorError:
        raise HTTPException(409, "无法确认执行结果，请核对原单") from None
    genrun.receive(db, j, receipt)


Action = Literal["quote", "reject", "cancel", "query", "reconcile", "fetch", "revoke", "deliver", "absent"]


@router.post("/{uid}/{action}")
def decide(key: str, uid: UUID, action: Action, data: Decision, db: Database):
    p, _ = project(db, key, MAKE if action in {"quote", "cancel", "fetch", "deliver"} else MANAGE)
    j = job(db, key, uid)
    if action == "deliver" and j.version_id:
        return {"version_id": j.version_id}
    expect(j.revision == data.revision)
    user = actor(db)
    if action == "deliver":
        return deliver(db, key, j)
    if action == "quote":
        expect(j.state in PRE)
        shot, _ = target(db, key, j.shot_id)
        if j.stage == "final" and j.inputs["fingerprint"] != origins.snapshot(shot)["fingerprint"]:
            require(db, key, MANAGE)
        pricing(db, j, p, shot, data.reason, "重新报价")
    elif action in ("reject", "cancel"):
        expect(j.state in PRE or action == "cancel" and j.state == "排队中")
        if action == "reject" and not data.reason:
            raise HTTPException(422, "请填写原因。")
        if j.state == "排队中":
            genledger.release(db, key, j.id, "取消任务")
            j.expires = None
        transition(
            j,
            "已取消" if action == "cancel" else "已驳回",
            user.name,
            "取消任务" if action == "cancel" else "驳回申请",
            data.reason,
        )
    elif action == "revoke":
        expect(j.token_hash)
        j.token_hash = None
        j.revision += 1
        j.history = [
            {"at": now().isoformat(), "by": user.name, "action": "撤销回调授权", "reason": data.reason},
            *j.history,
        ]
    elif action == "query":
        query(db, j, executor(p))
    elif action == "absent":
        expect(j.state == "待核账" and not j.external_id and not j.receipt and not j.upload)
        if not data.reason:
            raise HTTPException(422, "请填写原因。")
        genledger.release(db, key, j.id, data.reason)
        j.token_hash = None
        transition(j, "失败", user.name, "确认未接单", data.reason)
    elif action == "reconcile":
        expect(j.state == "待核账")
        if data.actual is None or not data.reason or not data.external_id:
            raise HTTPException(422, "请填写实付、外部单号和核账依据")
        genrun.assign_order(db, j, data.external_id)
        genledger.reconcile(db, key, j.id, data.actual, j.external_id, user.id, data.reason)
        j.actual = data.actual
        transition(j, "待核账", user.name, "人工核账", data.reason)
        genrun.settled(j)
    elif action == "fetch":
        expect(j.state == "取回失败")
        transition(j, "取回中", user.name, "重新取回")
        j.wake = now()
    activity(
        db,
        key,
        {"query": "查询原单", "reconcile": "人工核账"}.get(action, j.history[0]["action"]),
        j.id,
        reason=data.reason,
    )
    db.commit()
    return {"id": uid}
