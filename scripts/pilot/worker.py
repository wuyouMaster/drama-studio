"""D04. Run with backend/.venv/bin/python scripts/pilot/worker.py.

A disposable PostgreSQL cluster, temporary media and a local OSS-compatible
endpoint are the only targets. The live lease takeover adds about four minutes to the run.
"""

import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread, get_ident
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import alibabacloud_oss_v2 as oss
import av
import pgserver
from imageio_ffmpeg import get_ffmpeg_exe
from sqlalchemy import select
from sqlalchemy.orm import Session

BACKEND = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND))
from app import playback, storage
from app.db import engine
from app.models import Asset, Board, Episode, MediaVersion, Project, Shot


def report(**fields):
    print(json.dumps(fields, ensure_ascii=False), flush=True)


def digest(body):
    return sha256(body).hexdigest()


@contextmanager
def origin():
    """Use the OSS SDK over real loopback HTTP, including a controlled 503 response."""
    store = SimpleNamespace(files={}, offline=True, outages=0)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if store.offline:
                store.outages += 1
                self.send_response(503)
                body = b"<Error><Code>ServiceUnavailable</Code><Message>Test outage</Message></Error>"
            else:
                self.send_response(200)
                body = store.files[self.path]
            self.send_header("Content-Length", str(len(body)))
            self.send_header("x-oss-request-id", "local-drill")
            self.end_headers()
            self.wfile.write(body)

        def do_PUT(self):
            assert self.path not in store.files
            store.files[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_DELETE(self):
            store.files.pop(self.path, None)
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        client = oss.Client(
            oss.config.Config(
                region="cn-hangzhou",
                endpoint=f"http://127.0.0.1:{server.server_port}",
                disable_ssl=True,
                use_path_style=True,
                retry_max_attempts=1,
                credentials_provider=oss.credentials.StaticCredentialsProvider("test", "test"),
            )
        )
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(storage, "client", return_value=client):
                yield store
        finally:
            server.shutdown()
            thread.join()


def populate(folder, store):
    ids = []
    with Session(engine()) as db:
        db.add(Project(id="test", title="恢复演练"))
        db.flush()
        db.add(
            Board(
                id="ep1",
                project_id="test",
                subtitle="练习",
                root=str(folder),
                settings={"fps": 24},
            )
        )
        db.flush()
        db.add(Episode(board_id="ep1", project_id="test", number=1))
        for n in range(20):
            code = f"D{n + 1:02}"
            path = folder / f"{code}.mp4"
            subprocess.run(
                [
                    get_ffmpeg_exe(),
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"testsrc2=size=1920x1080:rate=24:duration=6,hue=h={n * 17}",
                    "-an",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "2",
                    "-preset",
                    "ultrafast",
                    "-crf",
                    "30",
                    "-pix_fmt",
                    "yuv420p",
                    str(path),
                ],
                check=True,
            )
            with av.open(path) as clip:
                s = clip.streams.video[0]
                assert (s.cctx.width, s.cctx.height, s.average_rate, s.frames) == (
                    1920,
                    1080,
                    24,
                    144,
                )
            blob = path.read_bytes()
            name = path.name
            if n == 1:
                store.files[f"/pilot/queue/media/{name}"] = blob
                name = "oss://cn-hangzhou/pilot/queue/media/" + name
                path.unlink()
            shot = Shot(
                id=uuid4(),
                board_id="ep1",
                code=code,
                position=n,
                info={"净帧": 144, "场": "A"},
            )
            asset = Asset(
                id=uuid4(),
                board_id="ep1",
                path=name,
                byte_size=len(blob),
                checksum=digest(blob),
            )
            db.add_all([shot, asset])
            db.flush()
            item = MediaVersion(
                slot="video",
                shot_id=shot.id,
                asset_id=asset.id,
                processing="排队中",
                duration_ms=6000,
                name=path.name,
                active=False,
                number=1,
                note="",
                review="待审核",
            )
            db.add(item)
            db.commit()
            ids.append(item.id)
    return ids


def snapshot(uid):
    with Session(engine()) as db:
        item = db.get(MediaVersion, uid)
        return item.processing, item.job


def crash(uid):
    # Fail ONLY this child after writing the poster and 360p output, before committing the metadata.
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os, signal
from app import playback
checkpoint = playback.checkpoint
def stop(uid, run, stage=None, progress=None, **kwargs):
    checkpoint(uid, run, stage, progress, **kwargs)
    if stage == "保存 480p":
        os.kill(os.getpid(), signal.SIGKILL)
playback.checkpoint = stop
playback.process_one()
""",
        ],
        cwd=BACKEND,
        check=False,
        timeout=45,
    )
    assert proc.returncode == -signal.SIGKILL
    status, job = snapshot(uid)
    assert status == "转码中" and job["stage"] == "保存 480p"
    return job["run"]


def live_lease(uid, folder):
    # A live worker stalls after its final write but before committing any playback references.
    # Wait the real production timeout, let a second worker finish, then release the stale one.
    stalled, release = Event(), Event()
    original = storage.persist
    main_thread = get_ident()

    def block(cfg, path, source, cleanup):
        value = original(cfg, path, source, cleanup)
        if get_ident() != main_thread and Path(source.name).name == "1080.mp4":
            stalled.set()
            assert release.wait(300)
        return value

    with patch.object(storage, "persist", block), ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(playback.process_one)
        try:
            assert stalled.wait(45)
            started = time.monotonic()
            status, first = snapshot(uid)
            assert status == "转码中" and first["stage"] == "保存 1080p"
            staged = [folder / name for name in first["_pending"]["files"]]
            assert len(staged) == 5 and all(file.is_file() for file in staged)
            assert not playback.process_one()
            with Session(engine()) as db:
                assert not playback.try_lock_project(db, "test")
            report(lease_seconds=playback.LEASE_SECONDS, healthy_owner_protected=True)
            while not playback.process_one():
                assert time.monotonic() - started < 300
                time.sleep(1)
            elapsed = time.monotonic() - started
            status, second = snapshot(uid)
            assert status == "已完成" and first["run"] != second["run"] and second["attempts"] == 2
            assert playback.LEASE_SECONDS - 1 <= elapsed < 300
            assert not any(file.exists() for file in staged)
        finally:
            release.set()
        assert worker.result(timeout=10)
        assert snapshot(uid) == (status, second)
        report(
            lease_to_completed_s=round(elapsed, 3), late_publish_blocked=True, expired_staged_files_removed=len(staged)
        )


def check_results(folder, store, ids):
    with Session(engine()) as db:
        assets = list(db.scalars(select(Asset)))
        assert len(assets) == 20 * 6
        assert len(list(folder.iterdir())) + len(store.files) == len(assets)
        assert set(db.scalars(select(MediaVersion.id))) == set(ids)
        sizes = []
        for asset in assets:
            body = (
                store.files["/" + asset.path.split("/", 3)[3]]
                if asset.path.startswith("oss://")
                else (folder / asset.path).read_bytes()
            )
            assert digest(body) == asset.checksum and len(body) == asset.byte_size
            sizes.append(len(body))
        histories = []
        for uid in ids:
            item = db.get(MediaVersion, uid)
            assert item.processing == "已完成" and not item.active and item.review == "待审核"
            assert item.preview_id and [r["height"] for r in item.renditions] == [
                360,
                480,
                720,
                1080,
            ]
            for level in item.renditions:
                asset = db.get(Asset, UUID(level["asset"]))
                assert not asset.retired and "#EXT-X-ENDLIST" in asset.playlist
                assert level["bandwidth"] > 0
            if item.job["attempts"] > 1:
                histories.append((item.name, item.job["attempts"], item.job["history"]))
        assert len(histories) == 4 and all(entry[1] == 2 for entry in histories)
        report(originals=20, covers=20, levels=80, bytes_verified=sum(sizes), attempts=histories)


def exercise(folder):
    with origin() as store:
        ids = populate(folder, store)
        report(queued=len(ids), source="1080p 24fps 6s")
        playback.warn_backlog()
        failed = crash(ids[0])
        pending = snapshot(ids[0])[1]["_pending"]
        leftovers = [folder / name for name in pending["files"] if (folder / name).is_file()]
        scratch = Path(tempfile.gettempdir()) / pending["folder"]
        assert len(leftovers) == 2 and scratch.is_dir()
        started = time.monotonic()
        assert playback.process_one()
        assert snapshot(ids[0])[0] == "已完成"
        assert not any(file.exists() for file in leftovers) and not scratch.exists()
        report(discarded_partial_outputs=len(leftovers), removed_dead_scratch=True)
        try:
            playback.checkpoint(ids[0], failed, "保存播放文件", 85)
        except playback.Cancelled:
            report(
                crash_to_completed_s=round(time.monotonic() - started, 3),
                stale_rejected=True,
            )
        else:
            raise AssertionError("Expired worker accepted")
        assert store.offline
        assert playback.process_one()
        assert store.outages >= 1
        status, job = snapshot(ids[1])
        report(oss_503=store.outages, status=status, error=job["error"])
        store.offline = False
        restored = time.monotonic()
        assert status == "排队中" and "retry_at" in job
        # The worker sees a nearly full temporary directory. Other processes use the real free-space reading.
        with patch.object(playback, "disk_usage", return_value=SimpleNamespace(free=0)):
            assert playback.process_one()
        status, job = snapshot(ids[2])
        report(temp_space=0, status=status, error=job["error"])
        assert status == "排队中" and "retry_at" in job and "空间" in job["error"]
        due = set(ids[1:3])
        while snapshot(ids[-2])[0] != "已完成":
            assert time.monotonic() - restored < 300
            if not playback.process_one():
                time.sleep(0.2)
            for uid in list(due):
                if snapshot(uid)[0] == "已完成":
                    report(
                        recovered=ids.index(uid) + 1,
                        seconds=round(time.monotonic() - restored, 3),
                    )
                    due.remove(uid)
        assert not due
        live_lease(ids[-1], folder)
        assert not playback.process_one()
        assert not list(Path(tempfile.gettempdir()).glob("studio-video-*"))
        check_results(folder, store, ids)


def main():
    logging.basicConfig(level=logging.WARNING)
    with TemporaryDirectory(prefix="studio-d04-") as tmp:
        base = Path(tmp).resolve()
        tempfile.tempdir = str(base)
        for key in list(os.environ):
            if key.startswith(("STUDIO_", "POSTGRES_", "OSS_", "V10_", "PG")) or key in ("DATABASE_URL", "MEDIA_DIR"):
                os.environ.pop(key)
        folder = base / "media" / "ep1"
        folder.mkdir(parents=True)
        os.environ.update(
            TMPDIR=tmp,
            MEDIA_DIR=str(folder.parent),
            STUDIO_STORAGE_CONFIG=str(base / "storage.json"),
            STUDIO_V10_CONFIG=str(base / "no-v10.json"),
            OSS_ACCESS_KEY_ID="pilot",
            OSS_ACCESS_KEY_SECRET="pilot",
        )
        (base / "db").mkdir()
        with pgserver.get_server(base / "db") as pg:
            os.environ["DATABASE_URL"] = pg.get_uri()
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                cwd=BACKEND,
                check=True,
            )
            try:
                exercise(folder)
            finally:
                engine().dispose()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all acceptance checks are active")
    main()
