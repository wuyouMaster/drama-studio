"""Fault recovery boundaries for the durable video worker."""

import errno
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_assignments import upload

from app import playback
from app.models import MediaVersion

pytest_plugins = ["test_library"]


@pytest.mark.anyio
async def test_outage_backoff_skips_waiting_jobs_then_allows_manual_retry(production, library, monkeypatch, caplog):
    admin, project, _, (a, b) = production
    ids = [
        UUID((await upload(admin, path, revision)).raise_for_status().json()["version"])
        for path, revision in ((a, 3), (b, 4))
    ]
    _, db = library
    monkeypatch.setattr(playback, "Session", lambda _: Session(db.get_bind(), join_transaction_mode="create_savepoint"))
    monkeypatch.setattr(playback, "select", lambda model: select(model).where(model.id.in_(ids)))
    current = 100
    monkeypatch.setattr(playback, "time", lambda: current)
    first = db.get(MediaVersion, ids[0])
    first.job = {"priority": True}
    db.commit()

    original = playback.publish

    def fail_first(uid, *args):
        if uid == ids[0]:
            raise OSError(errno.ENOSPC, "private path in exception")
        return original(uid, *args)

    monkeypatch.setattr(playback, "publish", fail_first)

    async def status():
        jobs = (await admin.get(project + "/media/jobs")).raise_for_status().json()
        return next(job for job in jobs if job["id"] == str(ids[0]))

    for attempt, delay in enumerate((5, 20, 60), start=1):
        assert playback.process_one()
        row = await status()
        assert row["status"] == "排队中"
        assert row["job"]["retry_at"] == current + delay and row["job"]["attempts"] == attempt
        assert len(row["job"]["history"]) == attempt
        assert "run" not in row["job"] and "private path" not in str(row)
        if attempt == 1:
            assert playback.process_one()
            assert db.get(MediaVersion, ids[1]).processing == "已完成"
        current += delay - 1
        assert not playback.process_one()
        current += 1
    assert playback.process_one()
    assert not playback.process_one()
    failed = await status()
    assert failed["status"] == "转码失败" and "空间不足" in failed["job"]["error"]
    assert "Manual retry required" in caplog.text and "private path" not in caplog.text
    assert (await admin.post(f"/api/v1/versions/{ids[0]}/retry")).is_success
    monkeypatch.setattr(playback, "publish", original)
    assert playback.process_one()
    done = await status()
    assert done["status"] == "已完成" and done["job"]["attempts"] == 5
    assert done["job"]["history"] == failed["job"]["history"]
    assert "error" not in done["job"] and "retry_at" not in done["job"]


def test_invalid_input_stops_immediately_and_only_keeps_recent_failures():
    item = SimpleNamespace(id="sample", processing="转码中", job={"stage": "提取封面"})
    for attempt in range(1, 12):
        item.processing = "转码中"
        item.job.update(stage="提取封面", attempts=attempt)
        playback.fail(item, ValueError("Invalid input"))
        assert item.processing == "转码失败" and "retry_at" not in item.job
        playback.enqueue(item)
    assert [record["attempt"] for record in item.job["history"]] == list(range(4, 12))


@pytest.mark.anyio
async def test_recovery_only_reaps_its_own_unpublished_staging(production, library, tmp_path, monkeypatch):
    from uuid import uuid4

    from app.models import Asset

    _, _, _, (a, _) = production
    board = a.split("/")[-3]
    _, db = library
    monkeypatch.setattr(playback, "Session", lambda _: Session(db.get_bind(), join_transaction_mode="create_savepoint"))
    monkeypatch.setattr(playback, "gettempdir", lambda: str(tmp_path))

    before, after = (str(uuid4()) for _ in range(2))
    poster = playback.output_id(before, 0)
    fresh = playback.output_id(after, 0)
    level = playback.output_id(before, 1)
    protected = tmp_path / f"{poster}.jpg"
    orphan = tmp_path / f"{level}.mp4"
    replacement = tmp_path / f"{fresh}.jpg"
    source = tmp_path / f"{uuid4()}.mp4"
    for file in (protected, orphan, replacement, source):
        file.write_bytes(b"fixture")
    db.add(Asset(id=poster, board_id=board, path=protected.name))
    db.commit()
    folder = tmp_path / f"studio-video-{before}-trial"
    folder.mkdir()
    pending = {"run": before, "folder": folder.name, "files": [protected.name, orphan.name]}
    playback.recover_files(tmp_path, source.name, pending)
    assert not folder.exists() and not orphan.exists()
    for invalid in (source.name, replacement.name, f"../{orphan.name}"):
        with pytest.raises(ValueError):
            playback.recover_files(tmp_path, source.name, {**pending, "files": [invalid]})
    assert all(file.read_bytes() == b"fixture" for file in (protected, replacement, source))

    calls = []
    monkeypatch.setattr(playback.storage, "remove", lambda cfg, key: calls.append(key))
    monkeypatch.setattr(
        playback.storage, "settings", lambda: playback.storage.Settings(access_id="test", access_secret="test")
    )
    playback.recover_files(tmp_path, "oss://cn-hangzhou/pilot/queue/media/" + source.name, pending)
    assert calls == ["queue/media/" + orphan.name]


def test_heartbeat_warning_omits_private_fields(monkeypatch):
    item = SimpleNamespace(
        processing="转码中", job={"heartbeat": 100, "run": "private", "_pending": {"folder": "private"}}
    )
    monkeypatch.setattr(playback, "time", lambda: 339)
    assert playback.public_job(item) == {"heartbeat": 100}
    monkeypatch.setattr(playback, "time", lambda: 340)
    assert playback.public_job(item) == {"heartbeat": 100, "stalled": True}
    item.processing = "已完成"
    assert "stalled" not in playback.public_job(item)


def test_large_publication_heartbeats_only_on_progress(tmp_path, monkeypatch):
    path = tmp_path / "sample.mp4"
    path.write_bytes(b"12345")
    beats = []
    clock = 0
    monkeypatch.setattr(playback, "monotonic", lambda: clock)
    with playback.PublishingSource(path, lambda: beats.append(clock)) as source:
        assert source.read(1) == b"1"
        clock = 10
        assert source.read(1) == b"2"
        clock = 19
        assert source.read(1) == b"3"
        clock = 20
        assert source.readinto(bytearray(2)) == 2
        clock = 30
        assert source.read(1) == b""
        source.seek(0)
        assert source.read() == b"12345"
    assert beats == [10, 20, 30]


@pytest.mark.anyio
@pytest.mark.parametrize("committed", [True, False], ids=["lost-receipt", "rolled-back"])
async def test_final_commit_ambiguity_preserves_published_files_and_reclaims_only_rolled_back_attempts(
    production, library, monkeypatch, committed
):
    from hashlib import file_digest
    from pathlib import Path

    from sqlalchemy.exc import OperationalError

    from app.models import Asset, Board

    admin, _, _, (a, _) = production
    uid = UUID((await upload(admin, a, 3)).raise_for_status().json()["version"])
    _, db = library
    folder = Path(db.get(Board, a.split("/")[-3]).root)
    injected = False
    now = 1000

    class Interrupted(Session):
        def commit(self):
            nonlocal injected
            version = self.identity_map.get(self.identity_key(MediaVersion, uid))
            if not injected and version and version.processing == "已完成":
                injected = True
                if committed:
                    super().commit()
                raise OperationalError(None, None, ConnectionError("lost acknowledgement"), connection_invalidated=True)
            super().commit()

    monkeypatch.setattr(
        playback, "Session", lambda _: Interrupted(db.get_bind(), join_transaction_mode="create_savepoint")
    )
    monkeypatch.setattr(playback, "select", lambda model: select(model).where(model.id == uid))
    monkeypatch.setattr(playback, "time", lambda: now)
    assert playback.process_one() and injected
    db.expire_all()
    item = db.get(MediaVersion, uid)
    if not committed:
        assert item.processing == "排队中" and not item.renditions and not item.preview_id
        leftovers = [folder / name for name in item.job["_pending"]["files"]]
        assert leftovers and all(file.exists() for file in leftovers)
        now += 5
        assert playback.process_one()
        db.refresh(item)
        assert not any(file.exists() for file in leftovers)
    assert item.processing == "已完成" and "_pending" not in item.job
    assert item.job["attempts"] == (1 if committed else 2)
    assert not playback.process_one()
    assert item.preview_id and item.renditions
    for ref in [item.preview_id] + [UUID(level["asset"]) for level in item.renditions]:
        asset = db.get(Asset, ref)
        with (folder / asset.path).open("rb") as source:
            assert file_digest(source, "sha256").hexdigest() == asset.checksum
