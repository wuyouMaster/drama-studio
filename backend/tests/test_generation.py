"""A production handoff from three previews to one identified, reviewable take."""

from hashlib import sha256
from io import BytesIO
from uuid import UUID, uuid4

import av
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_assignments import member
from test_inputs import catalog, release, states
from test_library import api_key

from app import generator, genrun
from app.models import Generation, MediaVersion

pytest_plugins = ["test_library"]
pytestmark = pytest.mark.anyio


@pytest.fixture
def queue(production, library, monkeypatch):
    admin, project, _, shots = production
    _, db = library
    monkeypatch.setenv("STUDIO_GENERATOR_MODE", "local")
    monkeypatch.setenv("STUDIO_GENERATOR_DRAFT_COST", "0")
    monkeypatch.setenv("STUDIO_GENERATOR_FINAL_COST", "0")
    monkeypatch.setattr(genrun, "Session", lambda _: Session(db.get_bind(), join_transaction_mode="create_savepoint"))
    body = {
        "request_id": str(uuid4()),
        "shot_id": shots[0].split("/")[-1],
        "unit": "USD",
        "revision": 1,
        "prompt": "码头，镜头缓推",
        "dialogue": "有船来了",
        "seconds": 2,
    }
    return admin, project + "/generation", body, db


async def jobs(client, base):
    return {r["id"]: r for r in (await client.get(base)).raise_for_status().json()["jobs"]}


async def approve(client, base, *ids, headers=None):
    rows = await jobs(client, base)
    return await client.post(
        base + "/approve",
        json={"jobs": [{"id": uid, "revision": rows[uid]["revision"]} for uid in ids]},
        headers=headers,
    )


async def action(client, base, uid, op, **options):
    row = (await jobs(client, base))[uid]
    return await client.post(base + f"/{uid}/{op}", json={"revision": row["revision"], **options})


async def balance(client, base):
    rows = (await client.get(base + "/ledger")).raise_for_status().json()["accounts"]
    return next(r for r in rows if r["unit"] == "USD")


async def test_human_selection_approval_and_provenance(production, queue):
    admin, base, body, db = queue
    _, project, other, _ = production
    async with member(admin, project, "制作") as (maker, _), member(admin, project, "审核") as (reviewer, rid):
        response = await maker.post(base + "/drafts", json=body)
        ids = response.raise_for_status().json()["ids"]
        assert (await maker.post(base + "/drafts", json=body)).json()["ids"] == ids
        assert (await maker.post(base + "/drafts", json={**body, "seconds": 3})).status_code == 409
        assert (await reviewer.post(base + "/drafts", json=body)).status_code == 403
        assert not genrun.process_one()
        assert (await approve(maker, base, *ids)).status_code == 403
        assert (await approve(admin, base, *ids, headers=await api_key(admin, project))).status_code == 401
        (await approve(admin, base, *ids)).raise_for_status()
        assert all(genrun.process_one() for _ in ids)
        rows = await jobs(maker, base)
        assert {r["state"] for r in rows.values()} == {"成功"}
        assert len({r["checksum"] for r in rows.values()}) == 3
        assert (await admin.get(other + f"/generation/{ids[0]}/video")).status_code == 404
        assert (await action(maker, base, ids[0], "deliver")).status_code == 409
        selected = ids[1]
        options = {"request_id": str(uuid4()), "unit": "CNY"}
        assert (await action(maker, base, selected, "refine", **options)).status_code == 403
        final = (await action(reviewer, base, selected, "refine", **options)).raise_for_status().json()["id"]
        assert (await action(reviewer, base, ids[0], "refine", request_id=str(uuid4()), unit="USD")).status_code == 409
        assert not genrun.process_one()
        assert (await approve(reviewer, base, final)).status_code == 403
        (await approve(admin, base, final)).raise_for_status()
        assert genrun.process_one()
        result = (await jobs(admin, base))[final]
        assert result["parent_id"] == selected and result["seed"] == rows[selected]["seed"]
        for uid, width in ((selected, 640), (final, 1280)):
            clip = (await maker.get(base + f"/{uid}/video")).raise_for_status().content
            with av.open(BytesIO(clip)) as video:
                assert video.streams.video[0].cctx.width == width
                assert len(list(video.decode(video=0))) == 48
        assert sha256(clip).hexdigest() == result["checksum"]
        assert not db.scalar(select(func.count()).select_from(MediaVersion))
        db.commit()
        url = base + f"/{final}/deliver"
        payload = {"revision": result["revision"]}
        delivery = (await maker.post(url, json=payload)).raise_for_status().json()
        assert (await maker.post(url, json=payload)).json() == delivery
        assert db.scalar(select(func.count()).select_from(MediaVersion)) == 1
        version = db.get(MediaVersion, UUID(delivery["version_id"]))
        assert version.review == "待审核" and not version.active
        assert version.origin["requested_by"] == rid and version.origin["approved_by"]
        assert version.origin["candidate_id"] == selected and version.origin["input_digest"] == result["fingerprint"]
        assert version.origin["source"] == "AI" and version.origin["checksum"] == result["checksum"]


async def test_approval_is_atomic_and_rechecks_price(queue, monkeypatch):
    admin, base, body, _ = queue
    monkeypatch.setenv("STUDIO_GENERATOR_DRAFT_COST", "?")
    ids = (await admin.post(base + "/drafts", json=body)).raise_for_status().json()["ids"]
    assert (await approve(admin, base, *ids)).status_code == 409
    assert all(r["quote"] is None for r in (await jobs(admin, base)).values())
    monkeypatch.setenv("STUDIO_GENERATOR_DRAFT_COST", "500")
    for uid in ids:
        (await action(admin, base, uid, "quote")).raise_for_status()
    (await admin.put(base + "/budgets/USD", json={"limit": 900, "revision": 0, "reason": "样片"})).raise_for_status()
    assert (await approve(admin, base, *ids)).status_code == 409
    assert (await balance(admin, base))["reserved"] == 0
    (await approve(admin, base, ids[0])).raise_for_status()
    assert (await balance(admin, base))["available"] == 400
    assert (await approve(admin, base, ids[1])).status_code == 409
    monkeypatch.setenv("STUDIO_GENERATOR_DRAFT_COST", "650")
    assert genrun.process_one()
    assert (await jobs(admin, base))[ids[0]]["state"] == "待复核"
    assert (await balance(admin, base))["reserved"] == 0
    assert (await approve(admin, base, ids[1])).status_code == 409
    assert (await jobs(admin, base))[ids[1]]["quote"] == 650
    (await approve(admin, base, ids[1])).raise_for_status()
    (await action(admin, base, ids[1], "cancel")).raise_for_status()
    (await action(admin, base, ids[2], "reject", reason="重做分镜")).raise_for_status()
    assert not genrun.process_one()
    assert (await balance(admin, base))["available"] == 900


async def test_reference_change_needs_explicit_confirmation(production, queue):
    admin, base, body, db = queue
    _, project, _, _ = production
    item = await catalog(admin, project, "归航")
    await release(admin, project, item, 0)
    async with member(admin, project, "制作") as (maker, owner):
        path = project + "/inputs/shots/" + body["shot_id"]
        selected = {"resource_id": item["id"], "owner_id": owner, "photo_id": item["photos"][0]["id"]}
        (await admin.put(path, json={"mode": "必需", "shot_revision": 1, "items": [selected]})).raise_for_status()
        ids = (await admin.post(base + "/drafts", json={**body, "revision": 2})).raise_for_status().json()["ids"]
        (await approve(admin, base, ids[0])).raise_for_status()
        assert genrun.process_one()
        old = (await jobs(maker, base))[ids[0]]
        assert old["refs"] == ["归航 V1"] and old["state"] == "成功"
        await release(admin, project, item, 1)
        assert (await approve(admin, base, ids[1])).status_code == 409
        options = {"request_id": str(uuid4()), "unit": "USD"}
        assert (await action(admin, base, ids[0], "refine", reason="复核", **options)).status_code == 409
        info = (await states(admin, project))["A"]
        decision = {"action": "改用", "resource_id": item["id"], "revision": 3, "shot_revision": info["shot_revision"]}
        (await maker.post(path + "/choices", json=decision)).raise_for_status()
        assert (await action(admin, base, ids[0], "refine", **options)).status_code == 409
        uid = (
            (await action(admin, base, ids[0], "refine", reason="按新版灯塔复核", **options))
            .raise_for_status()
            .json()["id"]
        )
        current = await jobs(admin, base)
        assert current[uid]["refs"] == ["归航 V2"] and current[ids[0]]["changed"]
        assert current[ids[0]]["checksum"] == old["checksum"]
        assert db.get(Generation, UUID(ids[0])).inputs["references"][0]["number"] == 1


async def test_failure_can_retry_one_only(queue, monkeypatch):
    admin, base, body, _ = queue
    ids = (await admin.post(base + "/drafts", json=body)).raise_for_status().json()["ids"]
    (await approve(admin, base, ids[2])).raise_for_status()

    def fail(*args):
        raise generator.GeneratorError()

    with monkeypatch.context() as patch:
        patch.setattr(generator, "render", fail)
        assert genrun.process_one()
    result = await action(admin, base, ids[2], "retry", request_id=str(uuid4()))
    uid = result.raise_for_status().json()["id"]
    assert (await action(admin, base, ids[2], "retry", request_id=str(uuid4()))).status_code == 409
    assert not genrun.process_one()
    (await approve(admin, base, uid)).raise_for_status()
    assert genrun.process_one()
    rows = await jobs(admin, base)
    assert len(rows) == 4 and rows[uid]["retry_of"] == ids[2] and rows[uid]["index"] == 3
    assert [rows[x]["state"] for x in [*ids, uid]] == ["待审批", "待审批", "失败", "成功"]


async def test_disposable_demo_prohibits_external_execution_and_accounts_for_local_files(queue, monkeypatch):
    admin, _, body, db = queue
    demo = (await admin.post("/api/v1/demo", json={"locale": "zh-CN"})).raise_for_status().json()["id"]
    project = f"/api/v1/projects/{demo}"
    base = project + "/generation"
    with monkeypatch.context() as patch:
        patch.setenv("STUDIO_GENERATOR_MODE", "http")
        patch.setenv("STUDIO_GENERATOR_PAID", "1")
        patch.setenv("STUDIO_GENERATOR_URL", "http://127.0.0.1:1")
        patch.setenv("STUDIO_GENERATOR_KEY", uuid4().hex)
        patch.setattr(generator, "quote", lambda _: pytest.fail("demo reached a vendor"))
        state = (await admin.get(base)).raise_for_status().json()
        assert not state["executor"]["enabled"]
        shot = next(r for r in state["shots"] if r["inputs"] not in {"缺参考", "待复核"})
        body.update(shot_id=shot["id"], revision=shot["revision"])
        uid = (await admin.post(base + "/drafts", json=body)).raise_for_status().json()["id"]
        assert (await jobs(admin, base))[uid]["state"] == "待报价"
    (await action(admin, base, uid, "quote")).raise_for_status()
    (await approve(admin, base, uid)).raise_for_status()
    assert (await admin.delete("/api/v1/demo/" + demo)).status_code == 409
    assert genrun.process_one()
    file = genrun.path(uid)
    assert file.is_file()
    media = (await admin.get(project + "/media/usage")).raise_for_status().json()
    generated = next(r for r in media["categories"] if r["name"] == "生成结果")
    assert generated["count"] == 1 and generated["bytes"] == file.stat().st_size
    assert all(uid != row["id"] for row in media["candidates"])
    (await admin.delete("/api/v1/demo/" + demo)).raise_for_status()
    assert not file.exists() and not db.get(Generation, UUID(uid))


async def test_executor_role_removed_while_queued(production, queue):
    admin, base, body, _ = queue
    _, project, _, _ = production
    async with member(admin, project, "制作") as (maker, owner):
        uid = (await maker.post(base + "/drafts", json=body)).raise_for_status().json()["id"]
        (await approve(admin, base, uid)).raise_for_status()
        (await admin.put(project + "/members/" + owner, json={"role": "只读"})).raise_for_status()
        assert (await maker.get(base)).status_code == 403
        assert genrun.process_one()
        assert (await jobs(admin, base))[uid]["state"] == "待复核"
        assert not genrun.path(uid).exists() and (await balance(admin, base))["reserved"] == 0
