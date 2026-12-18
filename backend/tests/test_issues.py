"""C01. Outstanding issues stay on the original comment when a take changes."""

from uuid import uuid4

import pytest
from test_assignments import upload
from test_concurrent_reviews import review, revision, shots, versions

pytest_plugins = ["test_concurrent_reviews"]
pytestmark = pytest.mark.anyio


def step(client, shot, event, action, message="", *, token=None, target=None):
    vid = target or shot["videos"][0]["id"]
    return client.post(
        f"{versions(shot)}/{vid}/issues/{event}",
        params=revision(shot),
        json={"action": action, "message": message, "request_id": token or str(uuid4())},
    )


async def test_individual_checks_survive_rework_and_replay(room):
    crew, project, race = room
    director, maker, producer = crew["审核"], crew["制作"], crew["制片"]

    async def current():
        return (await shots(director, project))["B03"]

    first = await current()
    old = first["videos"][-1]["id"]
    note = {"blocking": True, "message": "车门方向", "time_ms": 500, "version": old, "request_id": str(uuid4())}
    a, b = await race(review(director, first, "意见", **note), review(director, first, "意见", **note))
    eid = a.raise_for_status().json()["event_id"]
    assert b.raise_for_status().json()["event_id"] == eid
    assert a.json()["replayed"] != b.json()["replayed"]
    assert (await review(director, first, "意见", **{**note, "blocking": False})).status_code == 409
    assert (await review(director, first, "通过")).status_code == 409
    shot = await current()
    assert shot["shot_revision"] == first["shot_revision"] + 1
    assert (await review(maker, shot, "意见", blocking=True, message="越权阻塞")).status_code == 403
    second = (
        (await review(director, shot, "意见", blocking=True, version=old, message="反光方向"))
        .raise_for_status()
        .json()["event_id"]
    )
    shot = await current()
    (await review(maker, shot, "意见", message="可保留原声", version=old)).raise_for_status()
    assert len((await current())["issues"]) == 2
    assert (await step(maker, shot, eid, "回应问题", "已改", target=old)).status_code == 409
    assert (await step(director, shot, eid, "复核通过")).status_code == 409
    assert (await step(crew["只读"], shot, eid, "回应问题", "越权")).status_code == 403
    other = (await shots(maker, project))["A01"]
    assert (await step(maker, other, eid, "回应问题", "错镜")).status_code == 404
    token = str(uuid4())
    answer = await step(maker, shot, eid, "回应问题", "已翻转", token=token)
    assert not answer.raise_for_status().json()["replayed"]
    assert (await step(maker, shot, eid, "回应问题", "已翻转", token=token)).raise_for_status().json()["replayed"]
    assert (await step(maker, shot, eid, "回应问题", "改为近景", token=token)).status_code == 409
    (await step(maker, await current(), second, "回应问题", "已压暗")).raise_for_status()
    shot = await current()
    assert (await step(maker, shot, eid, "复核通过")).status_code == 403
    assert (await step(crew["管理员"], shot, eid, "复核通过")).status_code == 403
    (await step(director, shot, eid, "复核通过")).raise_for_status()
    shot = await current()
    assert [i["status"] for i in shot["issues"]] == ["已复核", "已回应"]
    assert (await review(producer, shot, "通过并采用")).status_code == 409
    (await step(director, shot, second, "仍需修改", "改成黄昏")).raise_for_status()
    (await step(maker, await current(), second, "回应问题", "再减两档曝光")).raise_for_status()
    shot = await current()
    assert (await step(director, shot, second, "豁免问题", " ")).status_code == 422
    (await step(director, shot, second, "豁免问题", "调色时统一处理")).raise_for_status()
    shot = await current()
    item = shot["issues"][1]
    assert not item["open"] and item["status"] == "已豁免"
    assert item["history"][-1]["by"].startswith("审核 · ") and item["history"][-1]["message"] == "调色时统一处理"
    assert all(row["version"] == shot["videos"][0]["id"] for row in item["history"])
    (await step(director, shot, eid, "重开问题", "方向仍不对")).raise_for_status()
    assert (await review(producer, shot, "通过")).status_code == 409
    (await step(maker, await current(), eid, "回应问题", "重新核实")).raise_for_status()
    (await step(director, await current(), eid, "复核通过")).raise_for_status()
    latest = await current()
    (await review(director, latest, "通过")).raise_for_status()
    (await review(producer, await current(), "通过并采用")).raise_for_status()
    queue = (await producer.get(project + "/tasks")).raise_for_status().json()
    task = next(t for t in queue["tasks"] if t["version_id"] == latest["videos"][0]["id"])
    assert task["status"] == "已完成"
    assert sum(e["action"] in ("通过", "通过并采用") for e in task["history"]) == 1
    assert (await crew["管理员"].delete("/api/v1/demo/" + project.split("/")[-1])).is_success


async def test_promote_note_and_keep_blockers_after_upload(room):
    crew, project, race = room
    director, maker, producer = crew["审核"], crew["制作"], crew["制片"]

    async def current():
        return (await shots(director, project))["A01"]

    shot = await current()
    token = str(uuid4())
    suggestion = {"message": "远处有穿帮", "request_id": token}
    event = (await review(maker, shot, "意见", **suggestion)).raise_for_status().json()["event_id"]
    assert (await step(maker, shot, event, "列为阻塞")).status_code == 403
    (await step(director, shot, event, "列为阻塞")).raise_for_status()
    assert (await review(maker, shot, "意见", **suggestion)).raise_for_status().json()["replayed"]
    shot = await current()
    old = shot["videos"][0]["id"]
    assert shot["videos"][0]["review"] == "已通过"
    adopt = await producer.put(versions(shot) + "/" + old, params={**revision(shot), "active": True})
    assert adopt.status_code == 409 and "阻塞" in adopt.json()["detail"]
    owner = (await maker.get("/api/v1/session")).json()["user"]["id"]
    (await review(director, shot, "退回返工", message="处理远景", owner_id=owner)).raise_for_status()
    shot = await current()
    (await step(maker, shot, event, "回应问题", "已修改")).raise_for_status()
    shot = await current()
    target = f"/api/v1/episodes/{shot['board']}/shots/{shot['id']}"
    new = (await upload(maker, target, shot["revision"], old)).raise_for_status().json()["version"]
    shot = await current()
    assert shot["videos"][0]["id"] == new and shot["issues"][0]["open"]
    assert (await review(director, shot, "通过")).status_code == 409
    assert (await step(director, shot, event, "复核通过", target=old)).status_code == 409
    ack, correction = await race(
        step(director, shot, event, "复核通过"), step(producer, shot, event, "仍需修改", "再看一遍")
    )
    assert sorted([ack.status_code, correction.status_code]) == [200, 409]
    latest = await current()
    checked = latest["issues"][0]
    assert len(checked["history"]) == 3 and checked["history"][-1]["version"] == new
    if checked["open"]:
        (await step(producer, latest, event, "回应问题", "已检查")).raise_for_status()
    else:
        (await step(director, latest, event, "重开问题", "核对细节")).raise_for_status()
        (await step(producer, await current(), event, "回应问题", "已检查")).raise_for_status()
    assert (await step(producer, await current(), event, "复核通过")).status_code == 403
    (await step(producer, await current(), event, "仍需修改", "需复验")).raise_for_status()
    assert (await step(producer, await current(), event, "豁免问题", "自行放行")).status_code == 403
    (await step(maker, await current(), event, "回应问题", "按意见完善")).raise_for_status()
    (await step(director, await current(), event, "复核通过")).raise_for_status()
    (await review(director, await current(), "通过")).raise_for_status()
