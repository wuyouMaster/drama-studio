"""Project-scoped video jobs and inventory. Cleanup only targets playback derivatives and delivered staging copies."""

from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from shutil import disk_usage
from tempfile import gettempdir
from typing import Literal
from uuid import UUID

import alibabacloud_oss_v2 as oss
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select, update

from . import playback, storage, transfers
from .access import MAKE, MANAGE, Database, actor, require
from .episodes import media_dir
from .models import (
    Asset,
    Board,
    Episode,
    ExternalShare,
    Generation,
    MediaVersion,
    ProductionFile,
    Project,
    ReleaseSource,
    Resource,
    Shot,
    Transfer,
)

router = APIRouter(prefix="/api/v1/projects/{pid}/media")


def check(db, pid, roles=None):
    require(db, pid, roles)
    project = db.get(Project, pid)
    if not project:
        raise HTTPException(404, "项目不存在")
    return project


def videos(pid):
    return (
        select(MediaVersion, Shot.code, Episode.number, Shot.archived, Episode.archived)
        .join(Shot, Shot.id == MediaVersion.shot_id)
        .join(Episode, Episode.board_id == Shot.board_id)
        .where(Episode.project_id == pid, MediaVersion.slot == "video")
        .order_by(MediaVersion.created.desc())
    )


def adaptive(v):
    return any(r.get("bandwidth") for r in v.renditions)


@router.get("/jobs")
def jobs(pid: str, db: Database):
    project = check(db, pid)
    rows = []
    for v, code, number, hidden, archived in db.execute(videos(pid)):
        rows.append(
            {
                "id": v.id,
                "shot": v.shot_id,
                "code": code,
                "episode": number,
                "version": v.number,
                "name": v.name,
                "archived": hidden or archived or project.archived,
                "poster": v.preview_id,
                "active": v.active,
                "review": v.review,
                "created": v.created,
                "status": v.processing or "排队中",
                "adaptive": adaptive(v),
                "levels": [r["label"] for r in v.renditions],
                "job": playback.public_job(v),
            }
        )
    return rows


class Action(BaseModel):
    action: Literal["取消", "优先", "恢复顺序", "重试", "生成 HLS", "重新生成"]


@router.post("/jobs/{uid}")
def change_job(pid: str, uid: UUID, data: Action, db: Database):
    check(db, pid, MAKE)
    v = db.scalar(videos(pid).where(MediaVersion.id == uid).with_for_update(of=MediaVersion))
    if not v:
        raise HTTPException(404, "未找到任务")
    status = v.processing or "排队中"
    action = data.action
    if action == "取消" and status in ("排队中", "转码中"):
        v.processing = "已取消"
        v.job = {**v.job, "stage": "已取消", "priority": False, "finished": playback.stamp()}
    elif action in ("优先", "恢复顺序") and status == "排队中":
        v.job = {**v.job, "priority": action == "优先"}
    elif (
        (action == "重试" and status in ("转码失败", "已取消"))
        or (action == "重新生成" and status == "已清理")
        or (action == "生成 HLS" and status == "已完成" and not adaptive(v))
    ):
        playback.enqueue(v)
    else:
        raise HTTPException(409, "任务状态已变化，请刷新后重试")
    db.commit()
    return {"id": uid}


def cloud(path):
    region, bucket, key = path[6:].split("/", 2)
    cfg = (
        storage.settings().model_copy(update={"region": region, "bucket": bucket, "mode": "oss", "cdn": False}).check()
    )
    return cfg, key


def cloud_size(path):
    try:
        cfg, key = cloud(path)
        return storage.client(cfg).head_object(oss.HeadObjectRequest(bucket=cfg.bucket, key=key)).content_length
    except (HTTPException, oss.exceptions.BaseError, OSError, ValueError):
        return None


def local_size(root, path):
    try:
        file = storage_path(root, path)
        return file.stat().st_size if file.is_file() else None
    except (OSError, ValueError, RuntimeError):
        return None


def storage_path(root, path):
    base = Path(root).resolve()
    file = (base / path).resolve()
    if not file.is_relative_to(base):
        raise ValueError
    return file


def disposable(a, board):
    name = f"{a.id}.mp4"
    if a.path.startswith("oss://"):
        return a.path.endswith("/media/" + name)
    folder = Path(board.root)
    return a.path == name and folder.resolve() == media_dir() / board.id and not (folder / name).is_symlink()


def inventory(db, pid, verify=False):
    boards = {b.id: b for b in db.scalars(select(Board).where(Board.project_id == pid))}
    owned = set(db.scalars(select(Episode.board_id).where(Episode.project_id == pid)))
    assets = {str(a.id): a for a in db.scalars(select(Asset).where(Asset.board_id.in_(boards)))}
    items = list(db.execute(videos(pid)))
    refs = Counter(
        str(ref) for ref in db.scalars(select(ReleaseSource.asset_id).join(Asset).where(Asset.board_id.in_(boards)))
    )
    kinds = {}
    for v in db.scalars(select(MediaVersion).join(Shot).where(Shot.board_id.in_(boards))):
        refs[str(v.asset_id)] += 1
        kinds[str(v.asset_id)] = {"video": "原片", "audio": "音频"}.get(v.slot, "分镜图")
        if v.preview_id:
            refs[str(v.preview_id)] += 1
            kinds[str(v.preview_id)] = "封面与缩略图"
        for level in v.renditions:
            refs[level["asset"]] += 1
            kinds[level["asset"]] = "播放文件"

    sizes = {}
    by_store = defaultdict(int)
    by_kind = defaultdict(int)
    counts = Counter()
    seen = {}
    unknown = 0

    def record(kind, place, identity, size):
        nonlocal unknown
        if identity in seen:
            return
        seen[identity] = size
        counts[kind] += 1
        by_kind[kind] += size or 0
        by_store[place] += size or 0
        if size is None:
            unknown += 1

    for key, a in assets.items():
        board = boards[a.board_id]
        if a.path.startswith("oss://"):
            place = "OSS"
            identity = a.path
            size = cloud_size(a.path) if verify else a.byte_size
            if verify:
                a.byte_size = size
        else:
            place = "本地" if a.board_id in owned else "外部引用"
            identity = str(Path(board.root) / a.path)
            size = local_size(board.root, a.path)
        sizes[key] = size
        record("待回收" if a.retired else kinds.get(key, "其他文件"), place, identity, size)

    for item in db.scalars(select(ProductionFile).where(ProductionFile.project_id == pid)):
        if item.path.startswith("oss://"):
            record("制作文件", "OSS", item.path, cloud_size(item.path) if verify else item.byte_size)
        else:
            root = media_dir() / ".production" / str(item.id)
            record("制作文件", "本地", str(root / item.path), local_size(root, item.path))

    # Unsubmitted takes are retained as provenance, never included in derivative cleanup.
    outputs = select(Generation.id, Generation.checksum, Generation.upload).where(Generation.project_id == pid)
    for uid, checksum, upload in db.execute(outputs):
        if checksum or upload:
            root = media_dir() / ".generation" / str(uid)
            name = "take.mp4" if checksum else "result.part"
            record("生成结果" if checksum else "上传分片", "本地", str(root / name), local_size(root, name))

    for resource in db.scalars(select(Resource).where(Resource.project_id == pid)):
        photos = []
        for photo in resource.photos:
            photo = photo.copy()
            external = boards.get(photo.get("board"))
            root = Path(external.root) if external else media_dir() / "resources" / str(resource.id)
            for attr, size_key in [("path", "size"), ("thumb", "thumbSize")]:
                path = photo.get(attr)
                if not path:
                    continue
                if path.startswith("oss://"):
                    if verify:
                        photo[size_key] = cloud_size(path)
                    record("资产参考图", "OSS", path, photo.get(size_key))
                else:
                    record("资产参考图", "外部引用" if external else "本地", str(root / path), local_size(root, path))
            photos.append(photo)
        if verify and photos != resource.photos:
            # A concurrent gallery edit must win over a slow cloud size check.
            db.execute(
                update(Resource)
                .where(Resource.id == resource.id, Resource.revision == resource.revision)
                .values(photos=photos)
                .execution_options(synchronize_session=False)
            )

    candidates = []
    for t in db.scalars(select(Transfer).where(Transfer.project_id == pid)):
        if t.upload_id:
            amount = t.spec["size"] if t.complete else None
            if not t.complete and verify:
                cfg = storage.settings()
                if transfers.target(cfg) == t.target:
                    try:
                        amount = sum(transfers.size(t, n) for n in transfers.list_remote(cfg, t))
                        if t.complete:
                            amount = t.spec["size"]
                    except HTTPException:
                        amount = None
        else:
            amount = sum(transfers.size(t, n) for n in t.received) if transfers.local(t).is_file() else None
        record("上传暂存", "OSS" if t.upload_id else "本地", t.id, amount)

        if (
            t.complete
            and t.owner[-1] == "web"
            and t.saved_path
            and seen.get(t.saved_path) == t.spec["size"]
            and amount == t.spec["size"]
            and (not t.upload_id or t.target == transfers.target(storage.settings()))
        ):
            candidates.append(
                {
                    "id": str(t.id),
                    "assets": [str(t.id)],
                    "temporary": True,
                    "name": t.spec["name"],
                    "detail": "上传暂存 · 已保存正式文件",
                    "bytes": amount,
                    "unknown": False,
                }
            )
    shared = {
        row["version_id"]
        for rows in db.scalars(
            select(ExternalShare.items).where(
                ExternalShare.project_id == pid,
                ExternalShare.kind == "client",
                ExternalShare.revoked.is_(None),
                ExternalShare.expires > datetime.now(UTC),
            )
        )
        for row in rows
    }
    for v, code, number, _, _ in items:
        ids = [x["asset"] for x in v.renditions]
        if (
            v.active
            or str(v.id) in shared
            or v.processing != "已完成"
            or not ids
            or not sizes.get(str(v.asset_id))
            or any(
                k not in assets
                or refs[k] != 1
                or assets[k].board_id not in owned
                or not disposable(assets[k], boards[assets[k].board_id])
                for k in ids
            )
        ):
            continue
        candidates.append(
            {
                "id": str(v.id),
                "assets": ids,
                "name": v.name,
                "detail": f"第 {number} 集 · {code} / V{v.number} · {v.review} · 未采用",
                "bytes": sum(sizes[k] or 0 for k in ids),
                "unknown": any(sizes[k] is None for k in ids),
            }
        )
    for key, a in assets.items():
        if a.retired and not refs[key] and a.board_id in owned and disposable(a, boards[a.board_id]):
            candidates.append(
                {
                    "id": key,
                    "assets": [key],
                    "name": "旧播放文件 · " + key[:8],
                    "detail": "已解除版本关联",
                    "bytes": sizes[key] or 0,
                    "unknown": sizes[key] is None,
                }
            )
    free = {}
    if actor(db).admin:
        for name, folder in [("媒体目录", media_dir()), ("转码临时目录", Path(gettempdir()))]:
            try:
                while not folder.exists() and folder.parent != folder:
                    folder = folder.parent
                free[name] = disk_usage(folder).free
            except OSError:
                continue
    return {
        "free": free,
        "stores": by_store,
        "categories": [{"name": k, "count": counts[k], "bytes": v} for k, v in by_kind.items()],
        "unknown": unknown,
        "candidates": candidates,
        "checked": datetime.now(UTC),
    }


@router.get("/usage")
def usage(pid: str, db: Database):
    check(db, pid)
    return inventory(db, pid)


@router.post("/verify")
def verify_usage(pid: str, db: Database):
    check(db, pid, MANAGE)
    result = inventory(db, pid, True)
    db.commit()
    return result


class Selection(BaseModel):
    id: UUID
    assets: list[UUID] = Field(min_length=1, max_length=8)


class Cleanup(BaseModel):
    confirm: Literal["清理所选素材"]
    selected: list[Selection] = Field(min_length=1, max_length=100)


def collect(db, ref):
    a = db.get(Asset, ref, with_for_update=True)
    if not a:
        return True
    if db.scalar(select(ReleaseSource.asset_id).where(ReleaseSource.asset_id == ref).limit(1)):
        return False
    if not a.retired or not disposable(a, db.get(Board, a.board_id)):
        return False
    try:
        if a.path.startswith("oss://"):
            cfg, key = cloud(a.path)
            storage.remove(cfg, key)
        else:
            (Path(db.get(Board, a.board_id).root) / a.path).unlink(missing_ok=True)
    except (HTTPException, oss.exceptions.BaseError, OSError, ValueError):
        return False
    db.delete(a)
    return True


@router.post("/cleanup")
def cleanup(pid: str, data: Cleanup, db: Database):
    check(db, pid, MANAGE)
    ids = {s.id for s in data.selected}
    # Lock adoption/worker updates and recompute eligibility before detaching anything.
    list(
        db.scalars(
            videos(pid).where(MediaVersion.id.in_(ids)).order_by(MediaVersion.id).with_for_update(of=MediaVersion)
        )
    )
    temps = {
        t.id: t
        for t in db.scalars(
            select(Transfer)
            .where(Transfer.project_id == pid, Transfer.id.in_(ids))
            .order_by(Transfer.id)
            .with_for_update()
        )
    }
    available = {x["id"]: x for x in inventory(db, pid)["candidates"]}
    targets = set()
    for selection in data.selected:
        entry = available.get(str(selection.id))
        if not entry or entry["assets"] != list(map(str, selection.assets)):
            raise HTTPException(409, "清理范围已变化，未删除文件，请重新核对")
        if entry.get("temporary"):
            t = temps.get(selection.id)
            if not t or (t.saved_path.startswith("oss://") and cloud_size(t.saved_path) != t.spec["size"]):
                raise HTTPException(409, "无法确认正式文件，已停止清理")
            t.expires = datetime.now(UTC)
            continue
        v = db.get(MediaVersion, selection.id)
        if v:
            original = db.get(Asset, v.asset_id)
            if original.path.startswith("oss://") and not cloud_size(original.path):
                raise HTTPException(409, "无法确认 OSS 原片，已停止清理")
            v.renditions = []
            v.processing = "已清理"
            v.job = {"attempts": v.job.get("attempts", 0), "finished": playback.stamp()}
        targets.update(selection.assets)
    db.flush()
    for ref in sorted(targets):
        asset = db.get(Asset, ref, with_for_update=True)
        if not asset or db.scalar(
            select(MediaVersion.id)
            .where(
                or_(
                    MediaVersion.asset_id == ref,
                    MediaVersion.preview_id == ref,
                    MediaVersion.renditions.contains([{"asset": str(ref)}]),
                )
            )
            .limit(1)
        ):
            raise HTTPException(409, "素材仍在使用或已清理，请刷新后重试")
        asset.retired = True
    # Persist the retry list before touching storage. Never delete original files.
    db.commit()
    failed = 0
    for ref in sorted(targets):
        if not collect(db, ref):
            failed += 1
        db.commit()
    for ref in sorted(temps):
        t = db.get(Transfer, ref, with_for_update=True)
        if t:
            try:
                if t.upload_id:
                    cfg = storage.settings()
                    if t.target != transfers.target(cfg):
                        raise ValueError
                    storage.remove(cfg, transfers.key(t))
                else:
                    transfers.local(t).unlink(missing_ok=True)
                db.delete(t)
            except (HTTPException, oss.exceptions.BaseError, OSError, ValueError):
                failed += 1
        db.commit()
    return {"removed": len(targets) + len(temps) - failed, "failed": failed}
