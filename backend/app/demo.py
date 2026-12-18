"""Administrator-managed, opt-in demo. Never infer ownership from a title."""

from contextlib import ExitStack
from pathlib import Path
from shutil import rmtree
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from . import demo_files, demo_seed, playback
from .access import Database, actor, admin
from .episodes import media_dir
from .models import (
    ApiKey,
    ApiReceipt,
    Asset,
    Board,
    Episode,
    MediaVersion,
    Member,
    Notice,
    ProductionFile,
    Project,
    Resource,
    ReviewEvent,
    Shot,
    ShotResource,
    Task,
    Transfer,
)

router = APIRouter(prefix="/api/v1/demo")
BUSY = "演示项目正在处理素材，请稍后重试"
UNSAFE = "演示项目包含无法安全清除的素材"


class DemoOptions(BaseModel):
    locale: Literal["zh-CN", "en"] = "zh-CN"


def serialize(db):
    admin(db)
    # Serialize the empty-library case too, when there is no row to lock yet.
    db.execute(text("SELECT pg_advisory_xact_lock(504283002)"))


@router.get("/cover", response_class=FileResponse)
def demo_cover(db: Database):
    admin(db)
    return FileResponse(demo_files.BUNDLE / "train.webp", media_type="image/webp")


@router.post("")
def import_demo(db: Database, options: DemoOptions | None = None):
    serialize(db)
    options = options or DemoOptions()
    existing = db.scalar(select(Project.id).where(Project.is_demo))
    if existing:
        return {"id": existing, "created": False}

    pid = str(uuid4())
    project = Project(id=pid, is_demo=True, title="Tide Line" if options.locale == "en" else "潮汐线")
    db.add(project)
    db.flush()
    boards = [str(uuid4()), str(uuid4())]
    try:
        with ExitStack() as rollback:
            for key in boards:
                root = demo_files.board_root(key)
                root.mkdir(parents=True)
                rollback.callback(rmtree, root)
                demo_files.install(key)
            demo_seed.seed(db, project, actor(db), options.locale, boards)
            db.commit()
            rollback.pop_all()
    except OSError as exc:
        raise HTTPException(503, "演示素材暂不可用，请检查安装文件") from exc
    return {"id": pid, "created": True}


def owned_paths(db, pid, boards):
    """Reconstruct paths from server-generated IDs. Never trust upload metadata as a deletion path."""
    base = media_dir()
    paths = set()

    def register(key, parent=base):
        try:
            name = str(UUID(str(key)))
        except ValueError as exc:
            raise HTTPException(409, UNSAFE) from exc
        path = parent / name
        if name != str(key) or parent.is_symlink() or path.is_symlink():
            raise HTTPException(409, UNSAFE)
        if path.exists():
            paths.add(path)
        return path

    from .models import Generation

    for job in db.scalars(select(Generation).where(Generation.project_id == pid).with_for_update(nowait=True)):
        if job.wake or job.lease:
            raise HTTPException(409, "请等生成任务结束再清除演示项目")
        register(job.id, base / ".generation")
    for item in db.scalars(select(ProductionFile).where(ProductionFile.project_id == pid).with_for_update(nowait=True)):
        if item.path.startswith("oss://"):
            raise HTTPException(409, UNSAFE)
        register(item.id, base / ".production")
    for board in boards:
        if Path(board.root) != register(board.id):
            raise HTTPException(409, UNSAFE)
    for item in db.scalars(select(Resource).where(Resource.project_id == pid).with_for_update(nowait=True)):
        if any(p.get(k, "").startswith("oss://") for p in item.photos for k in ("path", "thumb")):
            raise HTTPException(409, UNSAFE)
        register(item.id, base / "resources")
    for upload in db.scalars(select(Transfer).where(Transfer.project_id == pid).with_for_update(nowait=True)):
        if upload.target != "server" or upload.upload_id:
            raise HTTPException(409, UNSAFE)
        register(upload.id, base / ".transfers")

    # Foreign keys guard normal references. Also guard external board roots and JSON-only links.
    for root in db.scalars(select(Board.root).where(Board.project_id != pid)):
        other = Path(root).resolve()
        if not paths.isdisjoint((other, *other.parents)):
            raise HTTPException(409, UNSAFE)
    shared = db.scalar(
        text("""
        SELECT EXISTS (
            SELECT FROM resources r, jsonb_array_elements(r.photos) p, boards b
            WHERE r.project_id != :pid AND b.project_id = :pid AND b.id = p->>'board'
        ) OR EXISTS (
            SELECT FROM media_versions m JOIN shots s ON s.id=m.shot_id JOIN boards other ON other.id=s.board_id,
                 jsonb_array_elements(m.renditions) rendition, assets a JOIN boards b ON b.id=a.board_id
            WHERE other.project_id != :pid AND b.project_id = :pid AND a.id::text = rendition->>'asset'
        )
    """),
        {"pid": pid},
    )
    if shared or db.scalar(
        select(Asset.id).join(Board).where(Board.project_id == pid, Asset.path.startswith("oss://"))
    ):
        raise HTTPException(409, UNSAFE)
    return paths


def remove_project(db, pid):
    if not playback.try_lock_project(db, pid):
        raise HTTPException(409, BUSY)
    project = db.scalar(select(Project).where(Project.id == pid, Project.is_demo).with_for_update(nowait=True))
    if not project:
        raise HTTPException(404, "演示项目不存在")
    boards = list(db.scalars(select(Board).where(Board.project_id == pid).with_for_update(nowait=True)))
    keys = {b.id for b in boards}
    episodes = select(Episode.board_id).where(Episode.project_id == pid).with_for_update(nowait=True)
    if keys != set(db.scalars(episodes)):
        raise HTTPException(409, UNSAFE)

    shots = select(Shot.id).where(Shot.board_id.in_(keys))
    versions = select(MediaVersion.id).where(MediaVersion.shot_id.in_(shots))
    db.execute(versions.with_for_update(nowait=True)).all()
    paths = owned_paths(db, pid, boards)
    # Only the built-in disposable demo supports deleting an entire release archive.
    from .models import Release
    from .share_access import invalidate

    invalidate(db, key=pid)
    db.execute(delete(Release).where(Release.project_id == pid))
    api_keys = select(ApiKey.id).where(ApiKey.project_id == pid)
    db.execute(delete(ApiReceipt).where(ApiReceipt.key_id.in_(api_keys)))
    for model in (ApiKey, Notice, Member, Transfer, Task, ProductionFile):
        db.execute(delete(model).where(model.project_id == pid))
    db.execute(delete(ReviewEvent).where(ReviewEvent.version_id.in_(versions)))
    db.execute(delete(ShotResource).where(ShotResource.shot_id.in_(shots)))
    db.execute(delete(MediaVersion).where(MediaVersion.shot_id.in_(shots)))
    for model in (Resource, Episode, Board):
        db.execute(delete(model).where(model.project_id == pid))
    db.delete(project)
    db.flush()

    if not paths:
        db.commit()
        return

    # Move on the same volume, undo moves on rollback, purge only after a successful commit.
    with TemporaryDirectory(dir=media_dir(), prefix=".clear-demo-") as trash, ExitStack() as undo:
        for i, path in enumerate(paths):
            moved = path.rename(Path(trash) / str(i))
            undo.callback(moved.rename, path)
        db.commit()
        undo.pop_all()


@router.delete("/{pid}")
def clear_demo(pid: str, db: Database):
    serialize(db)
    try:
        remove_project(db, pid)
    except IntegrityError as exc:
        # Foreign keys also guard unexpected references from other projects.
        if getattr(exc.orig, "sqlstate", None) != "23503":
            raise
        raise HTTPException(409, UNSAFE) from exc
    except OperationalError as exc:
        if getattr(exc.orig, "sqlstate", None) not in {"55P03", "40P01"}:
            raise
        raise HTTPException(409, BUSY) from exc
    except OSError as exc:
        raise HTTPException(409, UNSAFE) from exc
    return {"id": pid}
