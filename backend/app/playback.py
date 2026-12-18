"""One durable video queue per database. Encoding never holds a review row lock."""

import errno
import logging
import subprocess
from contextlib import ExitStack, closing, contextmanager
from datetime import UTC, datetime
from hashlib import file_digest
from io import BufferedReader
from pathlib import Path
from shutil import disk_usage, rmtree
from tempfile import TemporaryDirectory, gettempdir
from threading import Event, Thread
from time import monotonic, time
from uuid import UUID, uuid4, uuid5

import alibabacloud_oss_v2 as oss
import av
from fastapi import APIRouter, HTTPException
from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image
from sqlalchemy import or_, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from . import storage, transfers
from .access import ADMIN, MAKE, Database, require
from .db import engine
from .library import resolve_asset
from .media import MOVIES
from .models import Asset, Board, MediaVersion, Project

router = APIRouter(prefix="/api/v1/versions")
log = logging.getLogger(__name__)
RETRY_SECONDS = (5, 20, 60)
LEASE_SECONDS = 240
TEMP_RESERVE = 16 * 1024**2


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


def heartbeat_expired(job):
    return job.get("heartbeat", 0) + LEASE_SECONDS <= time()


def public_job(item):
    data = {k: v for k, v in item.job.items() if k not in ("run", "_pending")}
    if item.processing == "转码中" and heartbeat_expired(item.job):
        data["stalled"] = True
    return data


def enqueue(item):
    item.processing = "排队中"
    item.job = {
        "attempts": item.job.get("attempts", 0),
        "queued": stamp(),
        "history": item.job.get("history", []),
        "_pending": item.job.get("_pending"),
    }


def failed_attempt(job, reason):
    # Keep actionable failures across manual retries without storing run tokens, paths or SDK messages.
    entry = {
        "attempt": job.get("attempts", 0),
        "stage": job.get("stage", "读取原片"),
        "reason": reason,
        "finished": stamp(),
    }
    return [*job.get("history", []), entry][-8:]


def failure(exc):
    if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return "可用空间不足，请检查临时盘和媒体盘", True
    if isinstance(exc, EncodingTimeout):
        return "编码超时", False
    if (
        isinstance(exc, (oss.exceptions.BaseError, ConnectionError, TimeoutError))
        or (isinstance(exc, DBAPIError) and exc.connection_invalidated)
        or isinstance(exc, HTTPException)
        and exc.status_code >= 500
        or isinstance(exc, OSError)
        and exc.errno in (errno.EIO, errno.ESTALE, errno.ETIMEDOUT)
    ):
        return "存储暂不可用，请检查连接和权限", True
    return "请检查原片、编码器及存储权限", False


def fail(item, exc):
    reason, transient = failure(exc)
    job = item.job
    count = job.get("retries", 0)
    history = failed_attempt(job, reason)
    item.job = {**job, "history": history, "error": job["stage"] + "失败 · " + reason}
    if transient and count < len(RETRY_SECONDS):
        delay = RETRY_SECONDS[count]
        log.warning("Video %s: %s. Retry in %ss", item.id, reason, delay)
        item.processing = "排队中"
        item.job.update(retry_at=time() + delay, retries=count + 1, queued=stamp())
    else:
        log.warning("Video %s: %s. Manual retry required (%s)", item.id, reason, type(exc).__name__)
        item.processing = "转码失败"
        item.job["finished"] = stamp()


class EncodingTimeout(TimeoutError):
    pass


class Cancelled(Exception):
    pass


def checkpoint(uid, run, stage=None, progress=None, *, pending=None):
    with Session(engine()) as db:
        item = db.get(MediaVersion, uid, with_for_update=True)
        if not item or item.processing != "转码中" or item.job.get("run") != run:
            raise Cancelled
        if stage or time() - item.job.get("heartbeat", 0) >= 10:
            item.job = {**item.job, "heartbeat": time()}
            if stage:
                item.job.update(stage=stage, progress=progress)
            if pending is not None:
                item.job["_pending"] = pending
            db.commit()


def check_space(tmp):
    if disk_usage(tmp).free < TEMP_RESERVE:
        raise OSError(errno.ENOSPC, "Low temporary space")


def render(source, tmp, report=None):
    from .streams import rates

    with av.open(str(source), format=MOVIES[source.suffix], options={"protocol_whitelist": "file"}) as video:
        stream = video.streams.video[0].cctx
        if stream.width * stream.height > 40_000_000:
            raise ValueError("Video exceeds pixel limit")

    def encode(*args):
        check_space(tmp)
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
                            raise EncodingTimeout
                        if report:
                            report()
                if encoder.returncode:
                    check_space(tmp)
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


def cloud_source(path):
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
    return cfg, key


def source_file(root, path, tmp, report):
    if not path.startswith("oss://"):
        return storage.Settings(), resolve_asset(root, path)
    cfg, key = cloud_source(path)
    source = tmp / ("source" + Path(key).suffix)
    result = storage.client(cfg).get_object(oss.GetObjectRequest(bucket=cfg.bucket, key=key))
    with closing(result.body) as body, source.open("xb") as dest:
        next_beat = monotonic() + 10
        for block in body.iter_bytes():
            dest.write(block)
            if monotonic() >= next_beat:
                report()
                next_beat = monotonic() + 10
        if dest.tell() != result.content_length:
            raise OSError(errno.EIO, "Incomplete source video")
    return cfg, source


class PublishingSource(BufferedReader):
    """Renew the claim during a long digest or upload, only while bytes are moving."""

    def __init__(self, file, report):
        super().__init__(file.open("rb", buffering=0))
        self.report = report
        self.next_beat = monotonic() + 10

    def pulse(self):
        if monotonic() >= self.next_beat:
            self.report()
            self.next_beat = monotonic() + 10

    def read(self, size=-1):
        data = super().read(size)
        if data:
            self.pulse()
        return data

    def readinto(self, buffer):
        size = super().readinto(buffer)
        if size:
            self.pulse()
        return size


def output_id(run, index):
    # A fresh UUID namespace per attempt makes cleanup independent of arbitrary supplied filenames.
    return uuid5(UUID(run), f"playback/{index}")


def recover_files(root, path, pending):
    """Reap an expired run's unpublished outputs, never its replacement's files."""
    run = str(UUID(pending["run"]))
    with Session(engine()) as db:
        disconnected = db.scalar(text("SELECT pg_try_advisory_xact_lock(504283003, hashtext(:run))"), {"run": run})
        names = []
        for index, name in enumerate(pending["files"]):
            ref = output_id(run, index)
            if name not in (f"{ref}.jpg", f"{ref}.mp4"):
                raise ValueError("Invalid staged file")
            if not db.get(Asset, ref):
                names.append(name)
    folder = Path(gettempdir()) / pending["folder"]
    # A still-live worker owns its scratch directory until its context exits.
    if (
        disconnected
        and folder.name == pending["folder"]
        and folder.name.startswith(f"studio-video-{run}-")
        and folder.is_dir()
    ):
        rmtree(folder)
    if path.startswith("oss://") and names:
        cfg, _ = cloud_source(path)
        for name in names:
            storage.remove(cfg, f"{cfg.prefix}/media/{name}")
    else:
        for name in names:
            (root / name).unlink(missing_ok=True)


def publish(uid, board_id, root, path, run, existing_cover):
    def report(stage=None, progress=None):
        checkpoint(uid, run, stage, progress)

    with TemporaryDirectory(prefix=f"studio-video-{run}-") as folder, ExitStack() as cleanup:
        tmp = Path(folder)
        pending = {"run": run, "folder": tmp.name, "files": []}
        checkpoint(uid, run, "读取原片", 2, pending=pending)
        check_space(tmp)
        cfg, source = source_file(root, path, tmp, report)
        poster, outputs = render(source, tmp, report)
        assets = []

        def save(file, stage, progress):
            ref = output_id(run, len(pending["files"]))
            name = str(ref) + file.suffix
            pending["files"].append(name)
            checkpoint(uid, run, stage, progress, pending=pending)
            with PublishingSource(file, report) as f:
                checksum = file_digest(f, "sha256").hexdigest()
                value = storage.persist(cfg, root / name, f, cleanup)
            playlist = None
            if file.suffix == ".mp4":
                playlist = file.with_suffix(".m3u8").read_text().replace(file.name, f"/api/v1/assets/{ref}")
            assets.append(
                Asset(
                    id=ref,
                    board_id=board_id,
                    path=value,
                    checksum=checksum,
                    byte_size=file.stat().st_size,
                    playlist=playlist,
                )
            )
            return ref

        cover = existing_cover or save(poster, "保存播放文件", 85)
        levels = []
        for i, (file, meta) in enumerate(outputs):
            ref = save(file, f"保存 {meta['label']}", 86 + i * 12 // len(outputs))
            levels.append(dict(meta, asset=str(ref)))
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
            item.job.pop("_pending", None)
            db.flush()
            # COMMIT can succeed even if its reply never arrives. From this point the
            # database owns cleanup: a rollback leaves the prior _pending journal intact.
            cleanup.pop_all()
            db.commit()


def try_lock_project(db, project_id):
    """Reserve a project for cleanup until this transaction ends, unless its worker is still publishing."""
    return db.scalar(text("SELECT pg_try_advisory_xact_lock(504283002, hashtext(:pid))"), {"pid": project_id})


def pick(db):
    # Serialize claims, not the full encode. A dead worker drops its run lock immediately.
    # If it hangs without disconnecting, a fresh run can fence it out after the heartbeat expires.
    if not db.scalar(text("SELECT pg_try_advisory_xact_lock(504283001)")):
        return None
    videos = select(MediaVersion).where(MediaVersion.slot == "video")
    active = db.scalar(videos.where(MediaVersion.processing == "转码中").with_for_update())
    if active:
        job = active.job
        if not heartbeat_expired(job) and not db.scalar(
            text("SELECT pg_try_advisory_xact_lock(504283003, hashtext(:run))"), {"run": job["run"]}
        ):
            return None
        return active
    retry_at = MediaVersion.job["retry_at"].as_float()
    return db.scalar(
        videos.where(
            or_(MediaVersion.processing.is_(None), MediaVersion.processing == "排队中"),
            or_(retry_at.is_(None), retry_at <= time()),
        )
        .order_by(
            (MediaVersion.job["priority"].as_boolean().is_(True)).desc(),
            retry_at.asc().nulls_last(),
            MediaVersion.created,
        )
        .limit(1)
        .with_for_update(skip_locked=True)
    )


def process_one():
    with engine().connect().execution_options(isolation_level="AUTOCOMMIT") as guard, ExitStack() as locks:
        with Session(engine()) as db:
            item = pick(db)
            if not item:
                return False
            asset = db.get(Asset, item.asset_id)
            uid, board_id, path = item.id, asset.board_id, asset.path
            board = db.get(Board, board_id)
            root = Path(board.root)
            # Shared for workers, exclusive for demo cleanup. An expired worker cannot block a takeover.
            args = {"pid": board.project_id}
            if not guard.scalar(text("SELECT pg_try_advisory_lock_shared(504283002, hashtext(:pid))"), args):
                return False
            locks.callback(guard.execute, text("SELECT pg_advisory_unlock_shared(504283002, hashtext(:pid))"), args)
            invalid_source = path.startswith("oss://") and db.get(Project, board.project_id).is_demo
            run = str(uuid4())
            if not guard.scalar(text("SELECT pg_try_advisory_lock(504283003, hashtext(:run))"), {"run": run}):
                return False
            locks.callback(guard.execute, text("SELECT pg_advisory_unlock(504283003, hashtext(:run))"), {"run": run})
            existing_cover = item.preview_id
            history = item.job.get("history", [])
            if item.processing == "转码中":
                history = failed_attempt(item.job, "执行中断，已重新领取")
                log.warning("Reclaiming interrupted video %s", uid)
            pending = item.job.get("_pending")
            item.processing = "转码中"
            item.job = {
                "_pending": pending,
                "run": run,
                "attempts": item.job.get("attempts", 0) + 1,
                "retries": item.job.get("retries", 0),
                "heartbeat": time(),
                "history": history,
                "started": stamp(),
                "stage": "读取原片",
                "progress": 2,
            }
            db.commit()
        try:
            if invalid_source:
                raise ValueError("Demo media must be local")
            if pending:
                recover_files(root, path, pending)
            publish(uid, board_id, root, path, run, existing_cover)
        except Cancelled:
            return True
        except Exception as exc:  # noqa: BLE001 - never log credentials, file names or signed URLs
            with Session(engine()) as db:
                item = db.get(MediaVersion, uid, with_for_update=True)
                if item and item.processing == "转码中" and item.job.get("run") == run:
                    fail(item, exc)
                    db.commit()
        return True


def warn_backlog():
    with Session(engine()) as db:
        size, age = db.execute(
            text("""
            SELECT count(*), extract(epoch FROM now() - min(coalesce((job->>'queued')::timestamptz, created)))
            FROM media_versions
            WHERE slot = 'video' AND (processing IS NULL OR processing = '排队中')
        """)
        ).one()
        if size >= 20 or age and age >= 300:
            log.warning("Transcode backlog: %s waiting, oldest %.0fs", size, age)


def loop(stop):
    cleanup_at = monitor_at = 0
    while not stop.is_set():
        try:
            if monotonic() >= monitor_at:
                monitor_at = monotonic() + 60
                warn_backlog()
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
