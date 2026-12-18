"""Phase A task acceptance, review handoff and reassignment boundaries."""

from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from test_library import AI, api_key

from app.demo_files import BUNDLE
from app.main import app

pytest_plugins = ["test_library"]
pytestmark = pytest.mark.anyio


async def post(client, path, **body):
    result = await client.post(path, json=body)
    assert result.is_success, result.text
    return result.json()["id"]


@asynccontextmanager
async def member(admin, project, role):
    credentials = {"username": "crew-" + uuid4().hex, "password": uuid4().hex}
    uid = await post(admin, "/api/v1/accounts", name=role, **credentials)
    (await admin.put(project + "/members/" + uid, json={"role": role})).raise_for_status()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        (await client.post("/api/v1/login", json=credentials)).raise_for_status()
        change = {"previous": credentials["password"], "password": uuid4().hex}
        (await client.post("/api/v1/password", json=change)).raise_for_status()
        yield client, uid


def plan(owner, shot):
    return {
        "title": "片头合成",
        "stage": "视频",
        "owner_id": owner,
        "shot_id": shot.split("/")[-1],
        "board_id": shot.split("/")[-3],
    }


async def upload(client, shot, revision, replaces=None, slot="video"):
    path = shot + f"/versions?slot={slot}&revision={revision}"
    if replaces:
        path += "&replaces=" + replaces
    name = "train.mp4" if slot == "video" else "train.webp"
    return await client.post(path, files={"file": (name, (BUNDLE / name).read_bytes())}, data={"note": "调整光线"})


async def tasks(client, project):
    board = (await client.get(project + "/tasks")).raise_for_status().json()
    return {t["id"]: t for t in board["tasks"]}


async def test_video_delivery_is_scoped_explicit_and_checked_twice(production):
    admin, project, other, (shot, unrelated) = production
    uid = (await admin.get("/api/v1/session")).json()["user"]["id"]
    body = plan(uid, shot)
    url = project + "/tasks"
    assert (await admin.post(url, json={**body, "shot_id": None})).status_code == 422
    tid = await post(admin, url, **body)
    route = url + "/" + tid
    action = route + "/actions?revision="
    await post(admin, action + "1", action="开始制作")
    assert (await admin.post(action + "2", json={"action": "提交验收", "message": "口头完成"})).status_code == 422
    vid = (await upload(admin, shot, 3)).raise_for_status().json()["version"]
    wrong = (await upload(admin, unrelated, 4)).raise_for_status().json()["version"]
    image = (await upload(admin, shot, 5, slot="S")).raise_for_status().json()["version"]
    eid = await post(admin, other + "/episodes", title="另一个项目", number=1)
    await post(
        admin,
        f"/api/v1/episodes/{eid}/shots?revision=1",
        镜号="A",
        场="S",
        场次={"title": "门前"},
        动作="走近",
        净帧=48,
    )
    sid = (await admin.get(f"/api/v1/boards/{eid}")).json()["rows"][0]["id"]
    foreign = (await upload(admin, f"/api/v1/episodes/{eid}/shots/{sid}", 2)).raise_for_status().json()["version"]
    assert (await admin.get(other + f"/tasks/{tid}/deliveries")).status_code == 404
    for invalid in (wrong, image, foreign):
        result = await admin.post(action + "2", json={"action": "提交验收", "delivery_id": invalid})
        assert result.status_code == 409
    choices = route + "/deliveries"
    assert [v["id"] for v in (await admin.get(choices)).json()] == [vid]
    await post(admin, action + "2", action="提交验收", delivery_id=vid)
    submitted = (await tasks(admin, project))[tid]
    assert submitted["requirement"] == "视频" and submitted["delivery"]["id"] == vid
    assert submitted["history"][0]["delivery_id"] == vid and not submitted["version_id"]
    assert (await admin.post(action + "3", json={"action": "验收通过"})).status_code == 409
    assert (await admin.put(route + "?revision=3", json=plan(uid, unrelated))).status_code == 409
    await post(admin, shot + f"/versions/{vid}/reviews?revision=6", action="退回返工", message="光线")
    returned = (await tasks(admin, project))[tid]
    assert returned["status"] == "进行中" and not returned["delivery_id"]
    assert returned["history"][0]["delivery_id"] == vid
    assert (await admin.get(choices)).json() == []
    assert (await admin.post(action + "4", json={"action": "提交验收", "delivery_id": vid})).status_code == 409
    new = (await upload(admin, shot, 7, replaces=vid)).raise_for_status().json()["version"]
    await post(admin, shot + f"/versions/{new}/reviews?revision=8", action="通过")
    assert (await tasks(admin, project))[tid]["status"] == "进行中"
    await post(admin, action + "4", action="提交验收", delivery_id=new)
    await post(admin, action + "5", action="验收通过")
    accepted = (await tasks(admin, project))[tid]
    assert accepted["status"] == "已完成" and accepted["delivery_id"] == new
    assert accepted["delivery"]["number"] == 2
    await post(admin, action + "6", action="重新打开")
    assert (await tasks(admin, project))[tid]["delivery_id"] is None


async def test_rework_inbox_reassign_revoke_and_reclaim(production):
    admin, project, _, (shot, _) = production
    async with member(admin, project, "制作") as (maker, uid), member(admin, project, "制片") as (producer, pid):
        key = await api_key(maker, project)
        vid = (await upload(admin, shot, 3)).raise_for_status().json()["version"]
        decision = shot + f"/versions/{vid}/reviews?revision="
        await post(admin, decision + "4", action="退回返工", message="修正运动方向")
        (task,) = (await tasks(producer, project)).values()
        assert task["needs_assignment"] and not task["owner_id"]
        tid = task["id"]
        notifications = (await producer.get("/api/v1/notices")).json()
        assert len([n for n in notifications if n["url"].endswith(tid) and "待接手" in n["body"]]) == 1
        assert (await upload(maker, shot, 5, replaces=vid)).status_code == 403
        path = project + f"/tasks/{tid}/assign?revision="
        assert (await maker.post(path + "1", json={"owner_id": uid})).status_code == 403
        await post(producer, path + "1", owner_id=uid)
        assert (await producer.post(path + "1", json={"owner_id": pid})).status_code == 409
        assert (await admin.post(decision + "5", json={"action": "更新返工"})).status_code == 409
        await post(maker, decision + "6", action="开始返工")
        membership = project + "/members/" + uid
        for _ in range(2):
            (await admin.put(membership, json={"role": None})).raise_for_status()
        assert (await maker.get(project + "/tasks")).status_code == 403
        assert (await maker.get(AI + "/project", headers=key)).status_code == 401
        released = (await tasks(producer, project))[tid]
        assert released["owner_id"] is None and released["needs_assignment"]
        assert released["revision"] == 4 and released["status"] == "进行中"
        assert [h["action"] for h in released["history"]][:3] == ["待接手", "开始返工", "改派任务"]
        assert released["history"][1]["owner_id"] == uid
        notifications = (await producer.get("/api/v1/notices")).json()
        assert len([n for n in notifications if n["url"].endswith(tid) and "待接手" in n["body"]]) == 2
        assert (await admin.post(decision + "7", json={"action": "更新返工"})).status_code == 409
        await post(producer, path + "4", owner_id=pid)
        assert not (await tasks(producer, project))[tid]["needs_assignment"]
        v2 = (await upload(producer, shot, 9, replaces=vid)).raise_for_status().json()["version"]
        await post(admin, shot + f"/versions/{v2}/reviews?revision=10", action="通过")
        assert (await tasks(admin, project))[tid]["status"] == "已完成"


async def test_role_change_releases_only_ineligible_unfinished_tasks(production):
    admin, project, other, (shot, _) = production
    async with member(admin, project, "制作") as (_, uid):
        first = project + "/tasks"
        (await admin.put(other + "/members/" + uid, json={"role": "制作"})).raise_for_status()
        note = await post(admin, first, title="检查音画", stage="审核", owner_id=uid)
        elsewhere = await post(admin, other + "/tasks", title="检查场景", stage="策划", owner_id=uid)
        video = await post(admin, first, **{**plan(uid, shot), "stage": "剪辑", "requirement": "视频"})
        closed = await post(admin, first, title="旧任务", stage="其他", owner_id=uid)
        await post(admin, first + f"/{closed}/actions?revision=1", action="取消任务", message="取消该镜")
        (await admin.put(project + "/members/" + uid, json={"role": "审核"})).raise_for_status()
        rows = await tasks(admin, project)
        assert rows[video]["needs_assignment"] and rows[video]["owner_id"] is None
        assert rows[note]["owner_id"] == uid and not rows[note]["needs_assignment"]
        assert (await admin.post(first + f"/{video}/assign?revision=2", json={"owner_id": uid})).status_code == 422
        assert (
            await admin.post(first + f"/{video}/actions?revision=2", json={"action": "开始制作"})
        ).status_code == 409
        assert (await tasks(admin, other))[elsewhere]["owner_id"] == uid
        (await admin.put("/api/v1/accounts/" + uid, json={"enabled": False})).raise_for_status()
        rows = await tasks(admin, project)
        assert rows[note]["needs_assignment"] and (await tasks(admin, other))[elsewhere]["needs_assignment"]
        assert rows[closed]["owner_id"] == uid and not rows[closed]["needs_assignment"]
        assert rows[video]["revision"] == 2
        await post(admin, first + f"/{closed}/actions?revision=2", action="重新打开")
        reopened = (await tasks(admin, project))[closed]
        assert reopened["owner_id"] is None and reopened["needs_assignment"]
