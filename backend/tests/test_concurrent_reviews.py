"""Review races use independent PostgreSQL transactions and authenticated API requests."""

import asyncio
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pgserver import get_server
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema

from app.access import COOKIE, digest
from app.db import session
from app.demo_files import BUNDLE
from app.main import app
from app.models import Account, Base, Login

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
def postgres(tmp_path_factory):
    # Never use a configured deployment database, including for schema creation.
    server = get_server(tmp_path_factory.mktemp("review-pg"), cleanup_mode="delete")
    try:
        yield server.get_uri().replace("postgresql://", "postgresql+psycopg://", 1)
    finally:
        server.cleanup()


@pytest.fixture
async def room(postgres, monkeypatch, tmp_path):
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("STUDIO_STORAGE_CONFIG", str(tmp_path / "storage.json"))
    schema = "test_" + uuid4().hex
    engine = create_engine(postgres, connect_args={"options": f"-c search_path={schema} -c statement_timeout=15000"})
    gate = None
    pids = set()

    def request_session():
        with Session(engine) as db:
            if gate:
                # Hold a live transaction in each worker until all requests have reached the database.
                pids.add(db.scalar(text("SELECT pg_backend_pid()")))
                gate.wait(timeout=10)
            yield db

    async def race(*requests):
        nonlocal gate
        pids.clear()
        gate = Barrier(len(requests))
        try:
            responses = await asyncio.gather(*requests)
            assert len(pids) == len(requests)
            return responses
        finally:
            gate = None

    monkeypatch.setitem(app.dependency_overrides, session, request_session)
    async with AsyncExitStack() as stack:
        stack.callback(engine.dispose)
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
            Base.metadata.create_all(connection)
        crew = {}
        accounts = {}
        with Session(engine) as db:
            for i, role in enumerate(("管理员", "审核", "制片", "制作", "只读")):
                account = Account(
                    username=f"crew-{i}", name=role, admin=role == "管理员", temporary=False, secret="unused"
                )
                db.add(account)
                db.flush()
                accounts[role] = account.id
                token = uuid4().hex
                db.add(
                    Login(digest=digest(token), account_id=account.id, expires=datetime.now(UTC) + timedelta(minutes=5))
                )
                client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test", cookies={COOKIE: token})
                crew[role] = await stack.enter_async_context(client)
            db.commit()

        admin = crew["管理员"]
        demo = (await admin.post("/api/v1/demo")).raise_for_status().json()
        project = "/api/v1/projects/" + demo["id"]
        for role, uid in accounts.items():
            if role != "管理员":
                (await admin.put(f"{project}/members/{uid}", json={"role": role})).raise_for_status()
        yield crew, project, race


async def shots(client, project):
    queue = (await client.get(project + "/reviews")).raise_for_status().json()
    return {s["code"]: s for s in queue["shots"] if s["number"] == 1}


def versions(s):
    return f"/api/v1/episodes/{s['board']}/shots/{s['id']}/versions"


def revision(s):
    return {"revision": s["revision"], "shot_revision": s["shot_revision"]}


def review(client, s, action, *, version=None, **fields):
    target = version or s["videos"][0]["id"]
    return client.post(f"{versions(s)}/{target}/reviews", params=revision(s), json={"action": action, **fields})


async def test_parallel_notes_are_append_only_and_replayed_once(room):
    crew, project, race = room
    director, producer = crew["审核"], crew["制片"]
    before = await shots(director, project)
    a, b = before["A01"], before["B03"]
    assert a["board"] == b["board"] and a["revision"] == b["revision"]
    assert b["videos"][0]["duration_ms"] == 5000
    start = {"message": "核对开场", "request_id": str(uuid4()), "time_ms": 0}
    end = {"message": "核对尾帧", "request_id": str(uuid4()), "time_ms": 4999}
    # Identical request IDs from different members must not suppress either person's note.
    other = {"message": "核对构图", "request_id": start["request_id"], "time_ms": 1250}
    first, duplicate, second, third = await race(
        review(director, a, "意见", **start),
        review(director, a, "意见", **start),
        review(producer, b, "意见", **end),
        review(producer, a, "意见", **other),
    )
    for result in (first, duplicate, second, third):
        result.raise_for_status()
    assert first.json()["event_id"] == duplicate.json()["event_id"]
    assert {first.json()["replayed"], duplicate.json()["replayed"]} == {True, False}
    replay = (await review(director, a, "意见", **start)).raise_for_status().json()
    assert replay["replayed"] and replay["event_id"] == first.json()["event_id"]
    conflict = await review(director, a, "意见", **{**start, "message": "另一条"})
    assert conflict.status_code == 409
    assert (await review(director, b, "意见", **start)).status_code == 409
    assert (await review(director, a, "意见", version=b["videos"][0]["id"], message="误投")).status_code == 404
    for ms in (-1, 5000, 60000):
        assert (await review(producer, b, "意见", message="越界", time_ms=ms)).status_code == 422

    after = await shots(director, project)
    for code, expected in (("A01", [start, other]), ("B03", [end])):
        assert revision(before[code]) == revision(after[code])
        events = [e for e in after[code]["videos"][0]["events"] if e["action"] == "意见"]
        assert sorted((e["request_id"], e["message"], e["time_ms"]) for e in events) == sorted(
            (e["request_id"], e["message"], e["time_ms"]) for e in expected
        )
    notices = (await crew["管理员"].get("/api/v1/notices")).raise_for_status().json()
    assert sum("核对开场" in n["body"] for n in notices) == 1


async def test_opposite_decisions_are_exclusive_and_do_not_block_another_shot(room):
    crew, project, race = room
    director, producer = crew["审核"], crew["制片"]
    before = await shots(director, project)
    b = before["B03"]
    assert b["videos"][0]["number"] == 2 and b["videos"][0]["review"] == "待复审"
    assert not b["videos"][0]["self_review_blocked"]
    assert (await shots(crew["管理员"], project))["B03"]["videos"][0]["self_review_blocked"]
    for role in ("管理员", "审核", "制作", "只读"):
        assert (await review(crew[role], b, "通过并采用")).status_code == 403
    for role in ("管理员", "制作", "只读"):
        assert (await review(crew[role], b, "通过")).status_code == 403
    assert (await review(crew["只读"], b, "意见", message="无权限")).status_code == 403
    approved, returned = await race(
        review(producer, b, "通过并采用"), review(director, b, "退回返工", message="调整反光")
    )
    assert sorted([approved.status_code, returned.status_code]) == [200, 409]
    changed = (await shots(director, project))["B03"]
    video = changed["videos"][0]
    (event,) = video["events"]
    assert changed["shot_revision"] == b["shot_revision"] + 1
    assert event["action"] == ("通过并采用" if approved.is_success else "退回返工")
    assert changed["last_change"]["action"] == event["action"]
    assert changed["last_change"]["by"] == event["reviewer"]
    assert video["review"] == ("已通过" if approved.is_success else "待返工")
    assert video["active"] is approved.is_success
    tasks = (await director.get(project + "/tasks")).raise_for_status().json()["tasks"]
    (task,) = [t for t in tasks if t["version_id"] == video["id"]]
    assert task["status"] == ("已完成" if approved.is_success else "待开始")
    assert (await review(director, b, "通过")).status_code == 409
    # A reviewer can still send their preserved draft as a note on that exact version.
    saved = await review(director, b, "意见", message="保留草稿", request_id=str(uuid4()))
    assert saved.raise_for_status().json()["shot_revision"] == changed["shot_revision"]
    annotated = (await shots(director, project))["B03"]
    assert revision(annotated) == revision(changed)
    assert annotated["videos"][0]["events"][0]["message"] == "保留草稿"
    assert annotated["last_change"] == changed["last_change"]
    # A02 still has the original shot revision, even though the episode revision has changed.
    assert (await review(director, before["A02"], "通过")).status_code == 200


async def test_competing_working_selections_keep_exactly_one_active_version(room):
    crew, project, race = room
    maker, producer, director = crew["制作"], crew["制片"], crew["审核"]
    a = (await shots(maker, project))["A01"]
    old = a["videos"][0]["id"]
    upload = await maker.post(
        versions(a),
        params={**revision(a), "slot": "video"},
        files={"file": ("new.mp4", (BUNDLE / "train.mp4").read_bytes())},
    )
    new = upload.raise_for_status().json()["version"]

    def select(client, shot, target, active=True):
        return client.put(f"{versions(shot)}/{target}", params={**revision(shot), "active": active})

    a = (await shots(maker, project))["A01"]
    assert (await select(maker, a, new)).status_code == 409
    (await review(director, a, "通过", version=new)).raise_for_status()
    a = (await shots(maker, project))["A01"]
    assert (await select(director, a, new)).status_code == 403
    (await select(maker, a, old, False)).raise_for_status()
    a = (await shots(maker, project))["A01"]
    assert len(a["videos"]) == 2 and all(v["review"] == "已通过" and not v["active"] for v in a["videos"])
    keep, replace = await race(select(maker, a, old), select(producer, a, new))
    assert sorted([keep.status_code, replace.status_code]) == [200, 409]
    latest = (await shots(maker, project))["A01"]
    winner = old if keep.is_success else new
    assert [v["id"] for v in latest["videos"] if v["active"]] == [winner]
    assert latest["shot_revision"] == a["shot_revision"] + 1
    audit = (await producer.get(project + "/activity")).raise_for_status().json()
    changes = [e for e in audit if e["target"] == a["id"] and e["action"] == "工作采用"]
    assert [e["details"]["version"] for e in changes] == [winner]


async def test_reassignment_invalidates_stale_resubmission_and_review(room):
    crew, project, _ = room
    maker, producer, director = crew["制作"], crew["制片"], crew["审核"]
    before = (await shots(producer, project))["B05"]
    old = before["videos"][0]
    assert old["review"] == "返工中"
    board = (await producer.get(project + "/tasks")).raise_for_status().json()
    (task,) = [t for t in board["tasks"] if t["version_id"] == old["id"]]
    (owner,) = [m["id"] for m in board["members"] if m["role"] == "制作"]
    assignment = await producer.post(
        f"{project}/tasks/{task['id']}/assign", params={"revision": task["revision"]}, json={"owner_id": owner}
    )
    assignment.raise_for_status()

    def submit(client, shot):
        return client.post(
            versions(shot),
            params={**revision(shot), "slot": "video", "replaces": old["id"]},
            data={"note": "统一色温"},
            files={"file": ("new.mp4", (BUNDLE / "train.mp4").read_bytes())},
        )

    assert (await submit(producer, before)).status_code == 409
    assert (await review(director, before, "更新返工")).status_code == 409
    latest = (await shots(maker, project))["B05"]
    assert latest["shot_revision"] == before["shot_revision"] + 1
    assert latest["last_change"]["action"] == "改派任务"
    assert latest["last_change"]["by"].startswith("制片")
    (current,) = latest["videos"]
    assert current["owner_id"] == owner
    submitted = (await submit(maker, latest)).raise_for_status().json()
    new, previous = (await shots(director, project))["B05"]["videos"]
    assert new["id"] == submitted["version"] and new["review"] == "待复审"
    assert new["owner_id"] == owner and previous["review"] == "已重交"
    assert new["replaces"] == previous["id"] == old["id"]


async def test_shot_editing_and_legacy_revision_guard(room):
    crew, project, race = room
    producer, creator = crew["制片"], crew["制作"]
    before = await shots(creator, project)
    a, b = before["A01"], before["B03"]

    def edit(client, shot, message, *, legacy=False):
        params = {"revision": shot["revision"]} if legacy else revision(shot)
        return client.put(
            f"/api/v1/episodes/{shot['board']}/shots/{shot['id']}",
            params=params,
            json={"镜号": shot["code"], "场": shot["scene"], "净帧": 120, "动作": message},
        )

    left, right = await race(edit(producer, a, "等车"), edit(creator, b, "抬手"))
    for response in (left, right):
        response.raise_for_status()
    assert (await edit(producer, before["A02"], "旧协议", legacy=True)).status_code == 409
    current = await shots(producer, project)
    assert current["A01"]["action"] == "等车" and current["B03"]["action"] == "抬手"
    assert current["A01"]["revision"] == a["revision"] + 2
    a = current["A01"]
    first, second = await race(edit(creator, a, "转身"), edit(producer, a, "举手"))
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    final = (await shots(producer, project))["A01"]
    assert final["action"] == ("转身" if first.is_success else "举手")
    assert final["shot_revision"] == a["shot_revision"] + 1
