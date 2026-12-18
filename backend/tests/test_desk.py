"""Check user queues, retained inputs and per-shot delivery replay across web and AI."""

from uuid import uuid4

import pytest
from test_assignments import member, plan, post
from test_library import AI, api_key

from app.demo_files import BUNDLE

pytest_plugins = ["test_library"]
pytestmark = pytest.mark.anyio


def clip():
    return {"video": ("train.mp4", (BUNDLE / "train.mp4").read_bytes())}


async def test_cross_channel_recovery_old_dialogue_and_readiness(production):
    admin, project, other, (a, _b) = production
    auth = await api_key(admin, project)
    ep = a.split("/")[-3]
    create = f"/api/v1/episodes/{ep}/shots"
    await post(admin, create + "?revision=3", 镜号="C", 场="S", 动作="告别", 台词="再会", 净帧=120)
    rows = (await admin.get("/api/v1/boards/" + ep)).json()["rows"]
    ids = [r["id"] for r in rows]
    assert len(ids) == 3
    body = {"request_id": str(uuid4()), "label": "站台三镜", "shots": [{"shot_id": x} for x in ids]}
    url = project + "/batches"
    result = (await admin.post(url, json=body)).raise_for_status().json()
    bid = result["id"]
    assert (await admin.post(url, json=body)).json() == result
    assert (await admin.post(url, json={**body, "label": "重用"})).status_code == 409
    assert (await admin.get(other + "/batches/" + bid)).status_code == 404
    link = url + "/" + bid + "/"
    first = (await admin.post(link + ids[0], files=clip())).raise_for_status().json()
    assert (await admin.post(link + ids[0], files=clip())).json() == first
    assert (await admin.post(link + ids[0], files=clip(), data={"job": "different"})).status_code == 409
    bad = await admin.post(link + ids[1], files={"video": ("bad.mp4", b"invalid")})
    assert bad.status_code == 422
    delivery = AI + "/shots/" + ids[1] + "/deliveries"
    params = {"revision": 4, "batch_id": bid, "job": "vendor-27"}
    for token in ("take", "take", "different-id"):
        r = await admin.post(delivery, headers={**auth, "Idempotency-Key": token}, params=params, files=clip())
        assert r.raise_for_status().json()["versions"][0]["number"] == 1
    items = (await admin.get(AI + "/batches/" + bid, headers=auth)).raise_for_status().json()["items"]
    assert [bool(i["receipt"]) for i in items] == [True, True, False]
    c = create + "/" + ids[2]
    (
        await admin.put(c + "?revision=6", json={"镜号": "C", "场": "S", "动作": "告别", "台词": "明天见", "净帧": 120})
    ).raise_for_status()
    last = (await admin.post(link + ids[2], files=clip())).raise_for_status().json()
    items = (await admin.get(url + "/" + bid)).json()["items"]
    assert items[2]["input_check"] and items[2]["changed"]
    assert all(item["receipt"]["number"] == 1 for item in items)
    assert items[2]["inputs"]["script"]["台词"] == "再会"
    brief = (
        (await admin.get(project + "/shots/" + ids[2] + "/brief?version=" + last["version"])).raise_for_status().json()
    )
    assert brief["current"]["script"]["台词"] == "明天见" and brief["origin"]["script"]["台词"] == "再会"
    receipt = items[1]["receipt"]["version"]
    origin = (await admin.get(project + "/shots/" + ids[1] + "/brief?version=" + receipt)).json()["origin"]
    assert origin["source"] == "AI" and origin["job"] == "vendor-27"
    assert (await admin.get(project + "/shots/" + ids[2] + "/brief?version=" + receipt)).status_code == 404
    desk = "/api/v1/desk?project=" + project.split("/")[-1]
    before = (await admin.get(desk)).raise_for_status().json()
    assert before["progress"]["picture"] == {"done": 0, "total": 3}
    assert len(before["reviews"]) == 3
    review = c + "/versions/" + last["version"] + "/reviews?revision="
    assert (await admin.post(review + "8", json={"action": "通过并采用"})).status_code == 409
    assert (await admin.post(review + "8", json={"action": "核对输入"})).status_code == 422
    await post(admin, review + "8", action="核对输入", message="已核对原版对白与替换配音")
    await post(admin, review + "9", action="通过并采用")
    after = (await admin.get(desk)).json()
    assert after["progress"] == {
        "work": {"done": 0, "total": 0},
        "picture": {"done": 1, "total": 3},
        "delivery": {"done": 0, "total": 0},
    }
    assert len(after["reviews"]) == 2
    assert (await admin.put(project + "/planning/required", json={"shot_ids": [ids[2]], "required": False})).is_success
    assert (await admin.get(desk)).json()["progress"]["picture"] == {"done": 0, "total": 2}


async def test_workbench_scopes_roles_and_task_owner(production):
    admin, project, other, (shot, _) = production
    sid = shot.split("/")[-1]
    async with member(admin, project, "制作") as (maker, uid), member(admin, project, "审核") as (reviewer, _):
        tasks = project + "/tasks"
        tid = await post(admin, tasks, **plan(uid, shot))
        path = tasks + "/" + tid + "/actions?revision="
        batch = {"label": "我的任务", "request_id": str(uuid4()), "shots": [{"shot_id": sid, "task_id": tid}]}
        url = project + "/batches"
        assert (await maker.post(url, json=batch)).status_code == 409
        await post(maker, path + "1", action="开始制作")
        prepared = (await maker.post(url, json=batch)).raise_for_status().json()
        assert (await admin.get(url + "/" + prepared["id"])).status_code == 404
        assert (await reviewer.get(url)).status_code == 403
        version = (
            (await maker.post(url + "/" + prepared["id"] + "/" + sid, files=clip()))
            .raise_for_status()
            .json()["version"]
        )
        data = (await maker.get("/api/v1/desk")).raise_for_status().json()
        assert list(data["projects"]) == [project.split("/")[-1]]
        assert data["tasks"][0]["mine"] and data["tasks"][0]["status"] == "进行中"
        assert data["reviews"][0]["mine"] and not data["reviews"][0]["can_review"]
        queue = (await reviewer.get("/api/v1/desk")).json()
        assert queue["reviews"][0]["id"] == version and queue["reviews"][0]["can_review"]
        assert any(version in n["url"] for n in queue["notices"])
        assert (await maker.get("/api/v1/desk?project=" + other.split("/")[-1])).status_code == 403
        await post(maker, path + "2", action="提交验收", delivery_id=version)
        await post(reviewer, shot + f"/versions/{version}/reviews?revision=4", action="通过")
        await post(admin, path + "3", action="验收通过")
        data = (await maker.get("/api/v1/desk")).json()
        assert data["progress"]["work"] == {"done": 1, "total": 1}
        assert data["progress"]["picture"] == {"done": 0, "total": 2}
        (await admin.put(project + "/members/" + uid, json={"role": None})).raise_for_status()
        assert not (await maker.get("/api/v1/desk")).json()["projects"]
        assert (await maker.get(url)).status_code == 403


async def test_edits_after_delivery_require_fresh_acknowledgement(production):
    from test_assignments import upload

    admin, _project, _, (shot, _) = production
    vid = (await upload(admin, shot, 3)).raise_for_status().json()["version"]
    actions = shot + f"/versions/{vid}/reviews?revision="
    for revision, line in [(4, "昨夜"), (6, "今晨")]:
        data = {"镜号": "A", "场": "S", "动作": "招手", "台词": line, "净帧": 24}
        (await admin.put(shot + "?revision=" + str(revision), json=data)).raise_for_status()
        endpoint = actions + str(revision + 1)
        assert (await admin.post(endpoint, json={"action": "通过并采用"})).status_code == 409
        review = (await admin.get("/api/v1/desk")).json()["reviews"][0]
        assert review["input_check"] and review["id"] == vid
        await post(admin, endpoint, action="核对输入", message="将单独配音")
    await post(admin, actions + "8", action="通过并采用")


async def test_new_missing_requirement_blocks_empty_selection_match(production):
    from test_inputs import catalog

    admin, project, _, (shot, _) = production
    asset = await catalog(admin, project, "候车室")
    sid = shot.split("/")[-1]
    inputs = project + "/inputs/shots/" + sid
    (await admin.put(inputs, json={"shot_revision": 1, "mode": "免资产"})).raise_for_status()
    async with member(admin, project, "制作") as (maker, uid):
        tid = await post(admin, project + "/tasks", **plan(uid, shot), check_inputs=True)
        await post(maker, project + f"/tasks/{tid}/actions?revision=1", action="开始制作")
        body = {"request_id": str(uuid4()), "label": "制作", "shots": [{"shot_id": sid, "task_id": tid}]}
        url = project + "/batches"
        bid = await post(maker, url, **body)
        new = {"mode": "必需", "shot_revision": 2, "items": [{"resource_id": asset["id"], "owner_id": uid}]}
        (await admin.put(inputs, json=new)).raise_for_status()
        link = url + "/" + bid
        vid = (await maker.post(link + "/" + sid, files=clip())).raise_for_status().json()["version"]
        item = (await maker.get(link)).json()["items"][0]
        assert item["changed"] and item["input_check"] and item["inputs"]["status"] == "免资产"
        review = shot + f"/versions/{vid}/reviews?revision=6"
        assert (await admin.post(review, json={"action": "通过并采用"})).status_code == 409
        brief = (await maker.get(project + "/shots/" + sid + "/brief")).json()
        assert brief["current"]["missing"] == ["候车室"]
