"""One durable video queue per database. Encoding never holds a review row lock."""

import logging
import subprocess
from contextlib import ExitStack, closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic
from uuid import UUID, uuid4

import alibabacloud_oss_v2 as oss
import av
from fastapi import APIRouter, HTTPException
from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image
from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from . import storage, transfers
from .access import ADMIN, MAKE, Database, require
from .db import engine
from .library import resolve_asset
from .media import MOVIES
from .models import Asset, Board, MediaVersion, Project

router = APIRouter(prefix="/api/v1/versions")
log = logging.getLogger(__name__)


def lookup(db, uid, retry=False):
    item = db.get(MediaVersion, uid, with_for_update=retry)
    if not item or item.slot != "video":
        raise HTTPException(404, "视频版本不存在")
    board = db.get(Board, db.get(Asset, item.asset_id).board_id)
    role = require(db, board.project_id, MAKE if retry else None)
    return item, role == ADMIN or role in MAKE


@router.get("/{uid}/playback")
def status(uid: UUID, db: Database):
    item, can_retry = lookup(db, uid)
    return {
        "processing": item.processing or "排队中",
        "poster": item.preview_id,
        "renditions": item.renditions,
        "can_retry": can_retry,
    }


@router.post("/{uid}/retry")
def retry_video(uid: UUID, db: Database):
    item, _ = lookup(db, uid, True)
    if item.processing != "转码失败":
        raise HTTPException(409, "只能重新处理转码失败的视频")
    enqueue(item)
    db.commit()
    return {"processing": "排队中"}


def stamp():
    return datetime.now(UTC).isoformat()


def enqueue(item):
    item.processing = "排队中"
    item.job = {"attempts": item.job.get("attempts", 0), "queued": stamp()}


class Cancelled(Exception):
    pass


def checkpoint(uid, run, stage=None, progress=None):
    with Session(engine()) as db:
        item = db.get(MediaVersion, uid, with_for_update=bool(stage))
        if not item or item.processing != "转码中" or item.job.get("run") != run:
            raise Cancelled
        if stage:
            item.job = {**item.job, "stage": stage, "progress": progress}
            db.commit()


def render(source, tmp, report=None):
    from .streams import rates

    with av.open(str(source), format=MOVIES[source.suffix], options={"protocol_whitelist": "file"}) as video:
        stream = video.streams.video[0].cctx
        if stream.width * stream.height > 40_000_000:
            raise ValueError("Video exceeds pixel limit")

    def encode(*args):
        with subprocess.Popen(
            [
                get_ffmpeg_exe(),
                "-nostdin",
                "-loglevel",
                "error",
                "-threads",
                "2",
                "-protocol_whitelist",
                "file",
                "-f",
                MOVIES[source.suffix],
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-sn",
                "-dn",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                *args,
            ],
            stderr=subprocess.DEVNULL,
        ) as encoder:
            deadline = monotonic() + 3600
            try:
                while encoder.poll() is None:
                    try:
                        encoder.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        if monotonic() > deadline:
                            raise TimeoutError
                        if report:
                            report()
                if encoder.returncode:
                    raise ValueError("Video encoding failed")
            finally:
                if encoder.poll() is None:
                    encoder.kill()

    if report:
        report("提取封面", 8)
    poster = tmp / "poster.jpg"
    encode("-vf", "thumbnail=8", "-frames:v", "1", "-q:v", "2", str(poster))
    with Image.open(poster) as frame:
        w, h = frame.size
        frame.thumbnail((960, 960))
        frame.convert("RGB").save(poster, "JPEG", quality=88)
    short = min(w, h)
    levels = [n for n in (360, 480, 720, 1080) if n <= short] or [short // 2 * 2]
    outputs = []
    for index, n in enumerate(levels):
        if report:
            report(f"编码 {n}p", 15 + int(68 * index / len(levels)))
        bitrate = {360: 800, 480: 1400, 720: 2800, 1080: 5200}.get(n, 500)
        manifest = tmp / f"{n}.m3u8"
        path = tmp / f"{n}.mp4"
        scale = f"-2:{n}" if w >= h else f"{n}:-2"
        encode(
            "-map",
            "0:a:0?",
            "-vf",
            f"scale={scale}",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "veryfast",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-maxrate",
            f"{bitrate}k",
            "-bufsize",
            f"{2 * bitrate}k",
            "-force_key_frames",
            "expr:gte(t,n_forced*2)",
            "-sc_threshold",
            "0",
            "-f",
            "hls",
            "-hls_time",
            "2",
            "-hls_playlist_type",
            "vod",
            "-hls_segment_type",
            "fmp4",
            "-hls_flags",
            "single_file+independent_segments",
            "-hls_segment_filename",
            str(path),
            str(manifest),
        )
        with av.open(str(path)) as video:
            stream = video.streams.video[0].cctx
            outputs.append(
                (
                    path,
                    {"label": f"{n}p", "width": stream.width, "height": stream.height, **rates(manifest.read_text())},
                )
            )
    return poster, outputs


def source_file(root, path, tmp):
    if not path.startswith("oss://"):
        return storage.Settings(), resolve_asset(root, path)
    region, bucket, key = path[6:].split("/", 2)
    cfg = (
        storage.settings()
        .model_copy(
            update={
                "mode": "oss",
                "region": region,
                "bucket": bucket,
                "prefix": key.rsplit("/media/", 1)[0],
                "cdn": False,
            }
        )
        .check()
    )
    source = tmp / ("source" + Path(key).suffix)
    result = storage.client(cfg).get_object(oss.GetObjectRequest(bucket=bucket, key=key))
    with closing(result.body) as body, source.open("xb") as dest:
        for block in body.iter_bytes():
            dest.write(block)
        if dest.tell() != result.content_length:
            raise OSError("Incomplete source video")
    return cfg, source


def publish(uid, board_id, root, path, run, existing_cover):
    def report(stage=None, progress=None):
        checkpoint(uid, run, stage, progress)

    with TemporaryDirectory(prefix="studio-video-") as folder, ExitStack() as cleanup:
        tmp = Path(folder)
        cfg, source = source_file(root, path, tmp)
        poster, outputs = render(source, tmp, report)
        report("保存播放文件", 85)
        assets = []

        def save(file):
            ref = uuid4()
            with file.open("rb") as f:
                value = storage.persist(cfg, root / (str(ref) + file.suffix), f, cleanup)
            playlist = None
            if file.suffix == ".mp4":
                playlist = file.with_suffix(".m3u8").read_text().replace(file.name, f"/api/v1/assets/{ref}")
            assets.append(
                Asset(id=ref, board_id=board_id, path=value, byte_size=file.stat().st_size, playlist=playlist)
            )
            return ref

        cover = existing_cover or save(poster)
        levels = []
        for i, (file, meta) in enumerate(outputs):
            report(f"保存 {meta['label']}", 86 + i * 12 // len(outputs))
            levels.append(dict(meta, asset=str(save(file))))
        with Session(engine()) as db:
            item = db.get(MediaVersion, uid, with_for_update=True)
            if not item or item.processing != "转码中" or item.job.get("run") != run:
                return
            db.add_all(assets)
            db.flush()
            for level in item.renditions:
                old = db.get(Asset, UUID(level["asset"]))
                if old and old.board_id == board_id:
                    old.retired = True
            item.preview_id = cover
            item.renditions = levels
            item.processing = "已完成"
            item.job = {**item.job, "progress": 100, "stage": "已完成", "finished": stamp()}
            db.commit()
        cleanup.pop_all()


def try_lock_project(db, project_id):
    """Reserve a project for cleanup until this transaction ends, unless its worker is still publishing."""
    return db.scalar(text("SELECT pg_try_advisory_xact_lock(504283002, hashtext(:pid))"), {"pid": project_id})


def process_one():
    # Session-scoped lock releases on disconnect, including after a worker crash.
    with engine().connect().execution_options(isolation_level="AUTOCOMMIT") as guard:
        if not guard.scalar(text("SELECT pg_try_advisory_lock(504283001)")):
            return False
        with ExitStack() as locks:
            locks.callback(guard.execute, text("SELECT pg_advisory_unlock(504283001)"))
            with Session(engine()) as db:
                item = db.scalar(
                    select(MediaVersion)
                    .where(
                        MediaVersion.slot == "video",
                        or_(MediaVersion.processing.is_(None), MediaVersion.processing.in_(["排队中", "转码中"])),
                    )
                    .order_by((MediaVersion.job["priority"].as_boolean().is_(True)).desc(), MediaVersion.created)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                if not item:
                    return False
                asset = db.get(Asset, item.asset_id)
                uid, board_id, path = item.id, asset.board_id, asset.path
                board = db.get(Board, board_id)
                root = Path(board.root)
                # The worker commits before encoding and uses several short transactions to publish.
                args = {"pid": board.project_id}
                if not guard.scalar(text("SELECT pg_try_advisory_lock(504283002, hashtext(:pid))"), args):
                    return False
                locks.callback(guard.execute, text("SELECT pg_advisory_unlock(504283002, hashtext(:pid))"), args)
                invalid_source = path.startswith("oss://") and db.get(Project, board.project_id).is_demo
                run = str(uuid4())
                existing_cover = item.preview_id
                item.processing = "转码中"
                item.job = {
                    "run": run,
                    "attempts": item.job.get("attempts", 0) + 1,
                    "started": stamp(),
                    "stage": "读取原片",
                    "progress": 2,
                }
                db.commit()
            try:
                if invalid_source:
                    raise ValueError("Demo media must be local")
                publish(uid, board_id, root, path, run, existing_cover)
            except Cancelled:
                return True
            except Exception as exc:  # noqa: BLE001 - isolate jobs, never log credentials or signed URLs
                log.warning("Video processing failed for %s (%s)", uid, type(exc).__name__)
                with Session(engine()) as db:
                    item = db.get(MediaVersion, uid, with_for_update=True)
                    if item and item.processing == "转码中" and item.job.get("run") == run:
                        reason = "编码超时" if isinstance(exc, TimeoutError) else "请检查原片、编码器及存储权限"
                        item.job = {**item.job, "error": item.job["stage"] + "失败 · " + reason, "finished": stamp()}
                        item.processing = "转码失败"
                        db.commit()
            return True


def loop(stop):
    cleanup_at = 0
    while not stop.is_set():
        try:
            if monotonic() >= cleanup_at:
                cleanup_at = monotonic() + 600
                with Session(engine()) as db:
                    transfers.expire(db)
            if not process_one():
                stop.wait(1.5)
        except Exception as exc:  # noqa: BLE001 - isolate jobs, never log credentials or signed URLs
            log.warning("Video queue unavailable (%s)", type(exc).__name__)
            stop.wait(5)


@contextmanager
def worker():
    stop = Event()
    thread = Thread(target=loop, args=(stop,), name="studio-video", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=3)
