"""F03/F04 — ASGI, real PostgreSQL savepoints and a loopback-only HTTP executor."""

from datetime import timedelta
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
import test_library
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import genrun
from app.main import app
from app.models import Base, Generation

pytest_plugins = ["test_library", "test_concurrent_reviews", "test_generator"]
pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def isolated(postgres, monkeypatch):
    engine = create_engine(postgres)
    monkeypatch.setattr(test_library, "engine", lambda: engine)
    monkeypatch.setattr(genrun, "engine", lambda: engine)
    try:
        Base.metadata.create_all(engine)
        yield
    finally:
        engine.dispose()


@pytest.fixture
async def studio(site, production, library, monkeypatch):
    client, project, _, shots = production
    _, db = library
    monkeypatch.setattr(genrun, "Session", lambda _: Session(db.get_bind(), join_transaction_mode="create_savepoint"))
    monkeypatch.setenv("STUDIO_GENERATOR_CALLBACK_BASE", "http://127.0.0.1:8100")
    url = project + "/generation"
    (
        await client.put(url + "/budgets/USD", json={"revision": 0, "limit": 5000, "reason": "HTTP 联调"})
    ).raise_for_status()
    body = {
        "request_id": str(uuid4()),
        "shot_id": shots[0].split("/")[-1],
        "revision": 1,
        "unit": "USD",
        "seconds": 2,
        "prompt": "灯塔远景",
        "dialogue": "",
    }
    ids = (await client.post(url + "/drafts", json=body)).raise_for_status().json()["ids"]
    assert len(set(ids)) == 3 and not site.posts
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8100") as executor:
        yield Studio(client, executor, url, ids, site, db)


class Studio:
    def __init__(self, client, executor, url, ids, site, db):
        self.client, self.executor, self.url, self.ids, self.site, self.db = client, executor, url, ids, site, db

    def step(self):
        worked = genrun.process_one()
        self.db.expire_all()
        return worked

    async def read(self, uid):
        result = (await self.client.get(self.url)).raise_for_status()
        assert self.site.key not in result.text and "callback_token" not in result.text
        return next(j for j in result.json()["jobs"] if j["id"] == uid)

    async def approve(self, *ids):
        prior = self.site.posts
        jobs = [{"id": uid, "revision": (await self.read(uid))["revision"]} for uid in ids]
        (await self.client.post(self.url + "/approve", json={"jobs": jobs})).raise_for_status()
        assert self.site.posts == prior

    async def run(self, scenario):
        uid = self.ids[0]
        self.site.scenario = scenario
        await self.approve(uid)
        assert self.step()
        assert self.site.posts == 1
        return uid, self.site.jobs[uid]

    def headers(self, uid):
        token = self.site.jobs[uid]["callback"]["callback_token"]
        return {"Authorization": f"Bearer {token}"}

    async def send(self, uid, action, **body):
        url = f"{self.url}/{uid}/{action}"
        body["revision"] = (await self.read(uid))["revision"]
        return await self.client.post(url, json=body)

    async def charge(self, uid):
        result = (await self.client.get(self.url + "/ledger?unit=USD")).raise_for_status().json()
        assert self.site.key not in str(result)
        (entry,) = (e for e in result["entries"] if e["job_id"] == uid)
        return entry


async def test_lost_submit_looks_up_original(studio):
    uid, job = await studio.run("lost")
    assert (await studio.read(uid))["state"] == "取回中"
    assert studio.site.reads == 1
    assert studio.step()
    result = await studio.read(uid)
    assert result["state"] == "成功" and result["checksum"] == sha256(job["data"]).hexdigest()
    assert result["external_id"] == job["receipt"]["external_id"]
    assert genrun.path(uid).read_bytes() == job["data"]
    assert not studio.step() and studio.site.posts == 1 and studio.site.reads == 2
    charge = await studio.charge(uid)
    assert charge["status"] == "已结算" and charge["actual"] == 500


async def test_callback_order_and_resumable_result(studio):
    uid, job = await studio.run("running")
    assert (await studio.read(uid))["state"] == "生成中"
    api = studio.executor
    url = f"/api/v1/execution/{uid}"
    auth = studio.headers(uid)
    data = job["data"]
    cut = len(data) // 2
    digest = sha256(data).hexdigest()

    async def emit(receipt, expected=200):
        response = await api.post(url + "/events", headers=auth, json=receipt)
        assert response.status_code == expected, response.text

    async def upload(offset, chunk, expected=200, checksum=digest):
        response = await api.put(
            url + "/result",
            content=chunk,
            headers={
                **auth,
                "Content-Range": f"bytes {offset}-{offset + len(chunk) - 1}/{len(data)}",
                "X-Content-Sha256": checksum,
            },
        )
        assert response.status_code == expected, response.text
        if expected == 200:
            assert response.json()["offset"] >= offset + len(chunk)

    running = dict(job["receipt"], seq=2)
    success = dict(running, status="succeeded", seq=3, actual=500, sha256=digest)
    await emit(running)
    active = await studio.read(uid)
    await emit(running)
    await emit(job["receipt"])
    await emit(dict(success, seq=2), 409)
    await emit(dict(success, actual=None), 422)
    await emit(dict(success, external_id="other"), 409)
    assert (await studio.read(uid))["revision"] == active["revision"]
    await upload(cut, data[cut:], 409)
    await upload(0, data[:cut])
    await upload(0, data[:cut])
    await upload(0, bytes(cut), 409)
    await upload(cut, data[cut:], 409, "0" * 64)
    await emit(success, 409)
    await upload(cut, bytes(len(data) - cut), 409)
    resume = (await api.get(url, headers=auth)).raise_for_status().json()["offset"]
    assert resume == cut
    await upload(resume, data[resume:])
    await emit(dict(success, sha256="0" * 64), 409)
    await emit(success)
    assert studio.step()
    result = await studio.read(uid)
    assert result["state"] == "成功" and result["checksum"] == digest
    assert genrun.path(uid).read_bytes() == data
    await upload(0, data[:cut])
    await emit(success)
    await emit(running)
    await emit(dict(success, seq=4, actual=499), 409)
    assert (await studio.read(uid))["revision"] == result["revision"]
    assert (await studio.charge(uid))["actual"] == 500
    assert not studio.step() and studio.site.posts == 1 and studio.site.reads == 0


async def test_task_tokens_are_scoped_expiring_and_revocable(studio, monkeypatch):
    monkeypatch.setenv("STUDIO_GENERATOR_LOOKUP", "0")
    studio.site.scenario = "running"
    first, second, _ = studio.ids
    await studio.approve(first, second)
    assert studio.step() and studio.step()
    api = studio.executor
    path = "/api/v1/execution/"
    auth = studio.headers(first)
    assert (await api.get(path + first)).status_code == 401
    assert (await api.get(path + first, headers=auth)).status_code == 200
    assert (await api.get(path + second, headers=auth)).status_code == 401
    assert (await api.get(studio.url, headers=auth)).status_code == 401
    assert (
        await api.post(path + second + "/events", json=studio.site.jobs[first]["receipt"], headers=auth)
    ).status_code == 401
    assert (await studio.read(first))["token_active"]
    (await studio.send(first, "revoke")).raise_for_status()
    assert not (await studio.read(first))["token_active"]
    assert (await api.get(path + first, headers=auth)).status_code == 401
    assert (await api.get(path + second, headers=studio.headers(second))).status_code == 200
    studio.db.get(Generation, UUID(second)).expires = genrun.now() - timedelta(seconds=1)
    studio.db.commit()
    assert (await api.get(path + second, headers=studio.headers(second))).status_code == 401
    assert studio.site.posts == 2 and studio.site.reads == 0


async def test_unsupported_lookup_goes_to_manual_reconciliation(studio, monkeypatch):
    monkeypatch.setenv("STUDIO_GENERATOR_LOOKUP", "0")
    uid, job = await studio.run("lost")
    assert (await studio.read(uid))["state"] == "待核账"
    assert (await studio.charge(uid))["status"] == "待核账"
    assert not studio.step() and not studio.step()
    assert studio.site.posts == 1 and studio.site.reads == 0
    record = {"actual": 500, "external_id": job["receipt"]["external_id"], "reason": "核对原始账单"}
    (await studio.send(uid, "reconcile", **record)).raise_for_status()
    entry = await studio.charge(uid)
    assert entry["status"] == "已结算" and entry["actual"] == 500
    assert entry["external_id"] == record["external_id"] and entry["reviewed_by"]
    assert studio.site.posts == 1


async def test_billed_amount_differs_from_quote(studio):
    uid, job = await studio.run("running")
    final = dict(job["receipt"], seq=2, actual=530, status="succeeded", sha256=sha256(job["data"]).hexdigest())
    job["receipt"] = final
    await studio.executor.post(f"/api/v1/execution/{uid}/events", headers=studio.headers(uid), json=final)
    assert (await studio.read(uid))["state"] == "待核账"
    entry = await studio.charge(uid)
    assert entry["status"] == "待核账" and entry["quoted"] == 500 and entry["reported"] == 530
    assert (await studio.send(uid, "absent", reason="原单已有回执")).status_code == 409
    assert not studio.step()
    (
        await studio.send(uid, "reconcile", actual=530, external_id=final["external_id"], reason="核对原单差额")
    ).raise_for_status()
    assert studio.step() and (await studio.read(uid))["state"] == "成功"
    entry = await studio.charge(uid)
    assert entry["actual"] == 530 and entry["status"] == "已结算"
    assert not studio.step() and studio.site.posts == 1


async def test_price_change_after_approval_prevents_post(studio):
    uid = studio.ids[0]
    await studio.approve(uid)
    studio.site.draft += 1
    assert studio.step()
    assert (await studio.read(uid))["state"] == "待复核"
    assert (await studio.charge(uid))["status"] == "已释放"
    assert not studio.step() and studio.site.posts == 0


async def test_broken_file_retry_only_fetches_then_refines(studio):
    uid, job = await studio.run("normal")
    original = job["data"]
    job["data"] = b"invalid"
    assert studio.step()
    assert (await studio.read(uid))["state"] == "取回失败"
    assert not genrun.path(uid).exists() and not studio.step()
    job["data"] = original
    (await studio.send(uid, "fetch")).raise_for_status()
    assert studio.step() and (await studio.read(uid))["state"] == "成功"
    assert studio.site.posts == 1 and studio.site.reads == 2
    assert (await studio.charge(uid))["actual"] == 500

    final = (await studio.send(uid, "refine", request_id=str(uuid4()), unit="USD")).raise_for_status().json()["id"]
    assert (await studio.read(final))["quote"] == 1500
    assert final not in studio.site.jobs
    await studio.approve(final)
    assert studio.step() and studio.step()
    child = studio.site.jobs[final]
    assert child["spec"]["parent_id"] == uid and child["spec"]["parent_external_id"] == job["receipt"]["external_id"]
    assert child["spec"]["seed"] == job["spec"]["seed"]
    assert child["fingerprint"][1]["parent.mp4"] == sha256(original).hexdigest()
    assert (await studio.read(final))["state"] == "成功"
    version = (await studio.send(final, "deliver")).raise_for_status().json()["version_id"]
    assert (await studio.send(final, "deliver")).raise_for_status().json()["version_id"] == version
    assert (await studio.charge(final))["actual"] == 1500
    assert not studio.step() and studio.site.posts == 2


async def test_worker_dies_after_executor_accepts(studio, monkeypatch):
    uid = studio.ids[0]
    await studio.approve(uid)
    submit = genrun.generator.submit

    def lose_receipt(*args):
        submit(*args)
        raise SystemExit

    with monkeypatch.context() as section:
        section.setattr(genrun.generator, "submit", lose_receipt)
        with pytest.raises(SystemExit):
            studio.step()
    assert (await studio.read(uid))["state"] == "提交中"
    studio.db.expire_all()
    studio.db.get(Generation, UUID(uid)).wake = genrun.now() - timedelta(seconds=1)
    studio.db.commit()
    assert studio.step() and studio.step()
    assert (await studio.read(uid))["state"] == "成功"
    assert (await studio.charge(uid))["actual"] == 500
    assert studio.site.posts == 1 and studio.site.reads == 2


async def test_execution_token_cannot_modify_frozen_batch(studio, production):
    uid, job = await studio.run("running")
    client, project, _, (shot, _) = production
    sid = shot.split("/")[-1]
    body = {"request_id": str(uuid4()), "label": "锁定制作清单", "shots": [{"shot_id": sid}]}
    url = project + "/batches"
    batch = (await client.post(url, json=body)).raise_for_status().json()
    path = f"{url}/{batch['id']}"
    before = (await client.get(path)).raise_for_status().json()
    assert before["items"][0]["receipt"] is None
    token = studio.headers(uid)
    assert (await studio.executor.get(f"/api/v1/execution/{uid}", headers=token)).status_code == 200
    edit = await studio.executor.post(url, headers=token, json={**body, "label": "换单"})
    assert edit.status_code == 401
    attach = await studio.executor.post(path + "/" + sid, headers=token, files={"video": ("take.mp4", job["data"])})
    assert attach.status_code == 401
    assert (await client.get(path)).raise_for_status().json() == before


async def test_verified_absent_order_releases_hold(studio, monkeypatch):
    monkeypatch.setenv("STUDIO_GENERATOR_LOOKUP", "0")
    uid = studio.ids[0]
    studio.site.scenario = "absent"
    await studio.approve(uid)
    assert studio.step() and not studio.step()
    pending = await studio.read(uid)
    assert pending["state"] == "待核账" and not pending["external_id"]
    assert studio.site.posts == 1 and not studio.site.jobs and studio.site.reads == 0
    assert (await studio.send(uid, "absent")).status_code == 422
    assert (await studio.charge(uid))["status"] == "待核账"
    (await studio.send(uid, "absent", reason="按请求号和账单核实未受理")).raise_for_status()
    assert (await studio.read(uid))["state"] == "失败"
    assert (await studio.charge(uid))["status"] == "已释放"
    summary = (await studio.client.get(studio.url + "/ledger")).raise_for_status().json()
    usd = next(row for row in summary["accounts"] if row["unit"] == "USD")
    assert (usd["reserved"], usd["spent"], usd["available"]) == (0, 0, 5000)
    assert not studio.step() and studio.site.posts == 1
