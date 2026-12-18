"""A batch freezes its inputs before rendering. Each shot commits separately."""

from hashlib import file_digest
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from . import planning, storage, tasks
from .access import MAKE, Database, activity, actor, require
from .media import add_version
from .models import DeliveryBatch, Episode, MediaVersion, Project, Shot, Task
from .origins import digest, snapshot
from .studio import FormData, lock_target

router = APIRouter(prefix="/api/v1/projects/{key}/batches")


class BatchShot(FormData):
    shot_id: UUID
    task_id: UUID | None = None
    shot_revision: int | None = Field(default=None, ge=1)


class Plan(FormData):
    label: str = Field(min_length=1, max_length=80)
    shots: list[BatchShot] = Field(min_length=1, max_length=50)


class WebPlan(Plan):
    request_id: UUID


class BatchInfo(BaseModel):
    id: UUID
    label: str
    created: str
    items: list[dict]


def owned(db, project, batch_id, lock=False):
    require(db, project, MAKE)
    query = select(DeliveryBatch).where(
        DeliveryBatch.project_id == project, DeliveryBatch.actor_id == actor(db).id, DeliveryBatch.id == batch_id
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    batch = db.scalar(query)
    key = db.info.get("api_key")
    if not batch or (key and batch.key_id and batch.key_id != key.id):
        raise HTTPException(404, "未找到本人的交付批次")
    return batch


def inspect_task(db, project, shot, tid, *, preparing):
    if not tid:
        return
    t = db.get(Task, UUID(str(tid)), with_for_update={"read": True}, populate_existing=True)
    if (
        not t
        or t.project_id != project
        or t.shot_id != shot.id
        or t.owner_id != actor(db).id
        or t.version_id
        or t.status != "进行中"
        or not tasks.needs_video(t)
    ):
        raise HTTPException(409, "请先核对本人的在制视频任务")
    if preparing:
        tasks.ensure_ready(db, t)


def prepare(db, project, data, request_id):
    require(db, project, MAKE)
    p = db.get(Project, project)
    if not p or p.archived:
        raise HTTPException(409, "项目不可用或已归档")
    user = actor(db)
    fingerprint = digest([data.label, [s.model_dump(mode="json") for s in data.shots]])
    token = f"batch:{project}:{user.id}:{request_id}"
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:token,0))"), {"token": token})
    old = db.scalar(
        select(DeliveryBatch).where(
            DeliveryBatch.project_id == project,
            DeliveryBatch.actor_id == user.id,
            DeliveryBatch.request_id == request_id,
        )
    )
    if old:
        if old.fingerprint != fingerprint:
            raise HTTPException(409, "批次编号已用于其他输入")
        return owned(db, project, old.id)
    ids = [item.shot_id for item in data.shots]
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "同一批次不能重复选择镜头")
    tasks.lock_plan(db, project)
    selected = planning.scoped_shots(db, project, ids, True)
    episodes = {
        e.board_id: e for e in db.scalars(select(Episode).where(Episode.board_id.in_({s.board_id for s in selected})))
    }
    items = []
    for item, shot in zip(data.shots, selected, strict=True):
        ep = episodes[shot.board_id]
        if item.shot_revision is not None and item.shot_revision != shot.revision:
            raise HTTPException(409, "该镜头已有变更，请核对最新状态后重试")
        inspect_task(db, project, shot, item.task_id, preparing=True)
        items.append(
            {
                "shot_id": str(shot.id),
                "episode": ep.board_id,
                "number": ep.number,
                "code": shot.code,
                "revision": ep.revision,
                "inputs": snapshot(shot, item.task_id),
                "receipt": None,
            }
        )
    key = db.info.get("api_key")
    batch = DeliveryBatch(
        project_id=project,
        actor_id=user.id,
        key_id=key.id if key else None,
        label=data.label,
        request_id=request_id,
        fingerprint=fingerprint,
        items=items,
    )
    db.add(batch)
    db.flush()
    activity(db, project, "准备交付批次", batch.id, count=len(items))
    return batch


def describe(db, batch):
    ids = [UUID(x["receipt"]["version"]) for x in batch.items if x["receipt"]]
    results = {str(v.id): v for v in db.scalars(select(MediaVersion).where(MediaVersion.id.in_(ids)))}
    shots = {
        str(s.id): s for s in db.scalars(select(Shot).where(Shot.id.in_([UUID(x["shot_id"]) for x in batch.items])))
    }
    items = []
    for entry in batch.items:
        receipt = entry["receipt"]
        video = results.get(receipt["version"]) if receipt else None
        shot = shots.get(entry["shot_id"])
        items.append(
            {
                **entry,
                "processing": video.processing if video else None,
                "review": video.review if video else None,
                "input_check": video.input_check if video else False,
                "changed": not shot or snapshot(shot)["fingerprint"] != entry["inputs"]["fingerprint"],
            }
        )
    return {"id": batch.id, "label": batch.label, "created": batch.created.isoformat(), "items": items}


def receive(db, project, batch_id, sid, file, note, job, cleanup):
    if not file or not file.size or file.size > 1024**3:
        raise HTTPException(422, "请选择不超过 1 GB 的视频文件")
    f = file.file
    checksum = (
        f"oss:{f.etag}:{file.size}" if isinstance(f, storage.ObjectReader) else file_digest(f, "sha256").hexdigest()
    )
    f.seek(0)
    fingerprint = digest([checksum, note, job])
    batch = owned(db, project, batch_id, lock=True)
    entry = next((x for x in batch.items if x["shot_id"] == str(sid)), None)
    if not entry:
        raise HTTPException(404, "镜头不在此交付批次中")
    prior = entry["receipt"]
    if prior:
        if fingerprint != prior["fingerprint"]:
            raise HTTPException(409, "该镜头已交付其他内容，请建立新批次")
        return db.get(MediaVersion, UUID(prior["version"])), prior
    ep, shot = lock_delivery(db, entry, sid)
    if ep.project_id != project:
        raise HTTPException(404, "未找到本项目的有效镜头")
    inspect_task(db, project, shot, entry["inputs"]["task_id"], preparing=False)
    video = add_version(
        db, ep, shot, "video", file, note, cleanup, prepared=entry["inputs"], batch_id=batch.id, job=job
    )
    receipt = {
        "version": str(video.id),
        "number": video.number,
        "revision": ep.revision,
        "fingerprint": fingerprint,
        "received": video.created.isoformat(),
    }
    batch.items = [{**row, "receipt": receipt} if row["shot_id"] == str(sid) else row for row in batch.items]
    return video, receipt


def lock_delivery(db, entry, sid):
    # Unlike normal blind uploads, a prepared delivery carries the exact earlier
    # input. Accept it as a separate, review-blocked candidate if inputs changed.
    ep = db.get(Episode, entry["episode"], with_for_update=True, populate_existing=True)
    if not ep:
        raise HTTPException(404, "未找到分集")
    return lock_target(db, ep.board_id, sid, ep.revision, None)


@router.get("")
def recent(key: str, db: Database):
    require(db, key, MAKE)
    rows = db.scalars(
        select(DeliveryBatch)
        .where(DeliveryBatch.project_id == key, DeliveryBatch.actor_id == actor(db).id)
        .order_by(DeliveryBatch.created.desc())
        .limit(50)
    )
    return [
        {
            "id": b.id,
            "label": b.label,
            "created": b.created,
            "total": len(b.items),
            "received": sum(bool(x["receipt"]) for x in b.items),
        }
        for b in rows
    ]


@router.post("")
def create(key: str, data: WebPlan, db: Database) -> BatchInfo:
    batch = prepare(db, key, data, str(data.request_id))
    result = describe(db, batch)
    db.commit()
    return result


@router.get("/{batch_id}")
def detail(key: str, batch_id: UUID, db: Database) -> BatchInfo:
    return describe(db, owned(db, key, batch_id))


@router.post("/{batch_id}/{sid}")
def upload(
    key: str,
    batch_id: UUID,
    sid: UUID,
    db: Database,
    video: Annotated[UploadFile | None, File()] = None,
    staged: Annotated[str, Form()] = "",
    note: Annotated[str, Form(max_length=500)] = "",
    job: Annotated[str, Form(max_length=120)] = "",
):
    require(db, key, MAKE)
    if staged:
        shot = db.get(Shot, sid)
        ep = db.get(Episode, shot.board_id) if shot else None
        if not ep or ep.project_id != key:
            raise HTTPException(404, "未找到本项目的有效镜头")
        video = storage.shots(db, shot.board_id, staged, {"video": video})["video"]
    with storage.media_transaction(db) as cleanup:
        _, receipt = receive(db, key, batch_id, sid, video, note, job, cleanup)
    return {"id": sid, **receipt}
