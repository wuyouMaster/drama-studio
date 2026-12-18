"""Required references, authorized exceptions and publication impact on actual users."""

from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from test_assignments import member, plan, post, tasks, upload

from app.demo_files import BUNDLE
from app.models import MediaVersion

pytest_plugins = ["test_library"]
pytestmark = pytest.mark.anyio


async def catalog(client, project, name):
    photos = ["train.webp", "window.webp", "port.webp"]
    result = await client.post(
        project + "/resources",
        data={"metadata": '{"name":"' + name + '","kind":"场景"}'},
        files=[("image", (photo, (BUNDLE / photo).read_bytes())) for photo in photos],
    )
    rid = result.raise_for_status().json()["id"]
    rows = (await client.get(project + "/inputs")).raise_for_status().json()["resources"]
    return next(r for r in rows if r["id"] == rid)


async def release(client, project, item, index):
    publish = project + "/inputs/resources/" + item["id"]
    data = {"revision": index + 1, "photo_id": item["photos"][index]["id"]}
    impact = (await client.post(publish + "/preview", json=data)).raise_for_status().json()
    data["token"] = impact["token"]
    result = (await client.post(publish + "/publish", json=data)).raise_for_status().json()
    assert result["number"] == index + 1 and result["revision"] == index + 2
    return impact


async def states(client, project):
    rows = (await client.get(project + "/inputs")).raise_for_status().json()["shots"]
    return {row["code"]: row for row in rows}


async def test_reference_requirements_grant_and_start_gate(production):
    admin, project, other, (a, b) = production
    foreign = await catalog(admin, other, "异项目")
    assets = [await catalog(admin, project, f"站台-{index}") for index in range(3)]
    for item in assets:
        assert (await release(admin, project, item, 0))["shots"] == []
    async with member(admin, project, "制作") as (maker, uid), member(admin, project, "制作") as (peer, _):
        sa, sb = (project + "/inputs/shots/" + shot.split("/")[-1] for shot in (a, b))
        assert (await states(maker, project))["A"]["status"] == "未核对"
        free = {"mode": "免资产", "shot_revision": 1}
        assert (await maker.put(sb, json=free)).status_code == 403
        (await admin.put(sb, json=free)).raise_for_status()
        assert (await states(maker, project))["B"]["status"] == "免资产"
        rows = [
            {"resource_id": item["id"], "owner_id": uid, "photo_id": item["photos"][0]["id"] if n < 2 else None}
            for n, item in enumerate(assets)
        ]
        required = {"mode": "必需", "shot_revision": 1, "items": rows}
        for bad in ({"resource_id": foreign["id"]}, {"owner_id": str(uuid4())}):
            wrong = {**required, "items": [{**rows[0], **bad}]}
            assert (await admin.put(sa, json=wrong)).status_code == 422
        (await admin.put(sa, json=required)).raise_for_status()
        assert (await admin.put(sa, json=required)).status_code == 409
        missing = (await states(maker, project))["A"]
        assert missing["status"] == "缺参考" and (missing["done"], missing["total"]) == (2, 3)
        assert missing["missing"] == ["站台-2 · 制作"]
        assert set(missing["linked"]) == {item["id"] for item in assets}
        tid = await post(admin, project + "/tasks", **plan(uid, a), check_inputs=True)
        start = project + f"/tasks/{tid}/actions?revision=1"
        assert (await maker.post(start, json={"action": "开始制作"})).status_code == 409
        assert "站台-2 · 制作" in (await tasks(maker, project))[tid]["blockers"]
        waive = sa + "/waiver"
        exception = {"shot_revision": 2, "reason": "无人物特写，暂用轮廓"}
        assert (await maker.post(waive, json=exception)).status_code == 403
        assert (await admin.post(waive, json={**exception, "reason": " "})).status_code == 422
        (await admin.post(waive, json=exception)).raise_for_status()
        assert (await states(maker, project))["A"]["status"] == "已豁免"
        assert not (await tasks(maker, project))[tid]["blockers"]
        assert (await admin.get(project + "/activity")).json()[0]["details"]["reason"] == exception["reason"]
        (await admin.post(waive, json={"shot_revision": 3, "reason": None})).raise_for_status()
        decision = {"action": "改用", "resource_id": assets[-1]["id"], "revision": 2, "shot_revision": 4}
        assert (await peer.post(sa + "/choices", json=decision)).status_code == 403
        (await maker.post(sa + "/choices", json=decision)).raise_for_status()
        final = (await states(maker, project))["A"]
        assert final["ready"] and final["status"] == "已就绪" and final["done"] == 3
        (await maker.post(start, json={"action": "开始制作"})).raise_for_status()


async def test_publish_affects_used_version_only_and_preserves_selection(production, library):
    admin, project, _, (a, b) = production
    item = await catalog(admin, project, "海边")
    rid = item["id"]
    await release(admin, project, item, 0)
    await release(admin, project, item, 1)
    ep = a.split("/")[-3]
    await post(admin, f"/api/v1/episodes/{ep}/shots?revision=3", 镜号="C", 场="S", 动作="招手", 净帧=24)
    shots = await states(admin, project)
    (
        await admin.put(f"/api/v1/episodes/{ep}/shots/{shots['C']['id']}/resources?revision=4", json={"ids": [rid]})
    ).raise_for_status()
    async with member(admin, project, "制作") as (maker, uid):
        sa, sb = (project + "/inputs/shots/" + shot.split("/")[-1] for shot in (a, b))
        row = {"resource_id": rid, "owner_id": uid, "photo_id": item["photos"][1]["id"]}
        data = {"mode": "必需", "shot_revision": 1, "items": [row]}
        (await admin.put(sa, json=data)).raise_for_status()
        entry = project + "/inputs/resources/" + rid
        proposed = {"revision": 3, "photo_id": item["photos"][2]["id"]}
        stale = (await admin.post(entry + "/preview", json=proposed)).raise_for_status().json()
        (await admin.put(sb, json=data)).raise_for_status()
        assert (await admin.post(entry + "/publish", json={**proposed, "token": stale["token"]})).status_code == 409
        assert (await admin.put(project + f"/resources/{rid}/archive?revision=3&archived=true")).status_code == 409
        assert (await maker.put(a + "/resources?revision=7", json={"ids": []})).status_code == 409
        before = await states(maker, project)
        assert before["A"]["ready"] and before["B"]["ready"] and not before["C"]["items"]
        assert (
            before["A"]["items"][0]["selected"]["checksum"] == sha256((BUNDLE / "window.webp").read_bytes()).hexdigest()
        )
        _, db = library
        take = UUID((await upload(maker, b, 7)).raise_for_status().json()["version"])
        original = db.get(MediaVersion, take).origin
        assert original["references"] == [before["B"]["items"][0]["selected"]]
        affected = await release(admin, project, item, 2)
        assert [r["code"] for r in affected["shots"]] == ["A", "B"]
        impact = await states(maker, project)
        for code in ("A", "B"):
            assert impact[code]["status"] == "待复核" and not impact[code]["ready"]
            assert impact[code]["items"][0]["selected"] == before[code]["items"][0]["selected"]
        assert impact["C"] == before["C"]
        notices = (await maker.get("/api/v1/notices")).json()
        assert len([n for n in notices if "参考待复核" in n["body"]]) == 2
        for path, action, revision in [(sa, "保留", 3), (sb, "改用", 4)]:
            decision = {"action": action, "resource_id": rid, "shot_revision": revision, "revision": 4}
            assert (await maker.post(path + "/choices", json={**decision, "revision": 3})).status_code == 409
            (await maker.post(path + "/choices", json=decision)).raise_for_status()
        after = await states(maker, project)
        assert after["A"]["ready"] and after["B"]["ready"]
        assert after["A"]["items"][0]["selected"] == before["A"]["items"][0]["selected"]
        updated = after["B"]["items"][0]["selected"]
        assert updated["number"] == 3 and updated["checksum"] == sha256((BUNDLE / "port.webp").read_bytes()).hexdigest()
        assert db.get(MediaVersion, take, populate_existing=True).origin == original
        old = after["A"]["items"][0]["selected"]["photo_id"]
        assert (await maker.get(f"/api/v1/resources/{rid}/photos/{old}")).content == (
            BUNDLE / "window.webp"
        ).read_bytes()
