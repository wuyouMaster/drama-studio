"""Web and automation credentials share a project, not approval authority."""

import pytest
from test_assignments import member, upload
from test_library import AI, api_key

from app.demo_files import BUNDLE

pytest_plugins = ["test_library"]
pytestmark = pytest.mark.anyio


async def test_approval_selection_signing_and_audit(production):
    admin, project, other, (shot, second) = production
    key = project.rsplit("/", 1)[1]
    async with (
        member(admin, project, "制片") as (producer, pid),
        member(admin, project, "制作") as (maker, mid),
        member(admin, project, "审核") as (reviewer, _),
        member(admin, project, "只读") as (viewer, _),
    ):
        grant = project + "/members/" + pid
        signer = {"role": "制片", "can_sign": True}
        log = project + "/activity"
        for client in (producer, maker, reviewer, viewer):
            assert (await client.get(project + "/reviews")).is_success
            assert (await client.put(grant, json=signer)).status_code == 403
        for client in (maker, reviewer, viewer):
            assert (await client.get(log)).status_code == 403
        assert (await admin.put(project + "/members/" + mid, json=signer)).status_code == 409
        for _ in range(2):
            (await admin.put(grant, json=signer)).raise_for_status()
        assert (await producer.get("/api/v1/session")).json()["sign_projects"] == [key]
        assert (await producer.get(other + "/activity")).status_code == 403

        reader = await api_key(producer, project, "read")
        writer = await api_key(producer, project)
        target = AI + "/shots/" + shot.split("/")[-1]
        for auth in (reader, writer):
            brief = (await producer.get(target, headers=auth)).raise_for_status().json()
            assert brief["shot_revision"] == 1 and brief["revision"] == 3
            assert (await admin.put(grant, json=signer, headers=auth)).status_code == 401
            assert (await admin.get(log, headers=auth)).status_code == 401

        # Another shot changes. A fresh single-shot client can still deliver its original take.
        assert (await upload(maker, second, 3)).is_success
        url = target + "/deliveries?revision=3&shot_revision=1"

        async def deliver(auth, request_id):
            return await producer.post(
                url,
                headers={**auth, "Idempotency-Key": request_id},
                files={"video": ("train.mp4", (BUNDLE / "train.mp4").read_bytes())},
            )

        assert (await deliver(reader, "read")).status_code == 403
        result = (await deliver(writer, "write")).raise_for_status().json()
        assert (await deliver(writer, "write")).json() == result
        assert (await deliver(writer, "stale")).status_code == 409
        version = result["versions"][0]["id"]
        path = shot + "/versions/" + version
        decision = path + "/reviews?revision=5"
        selection = path + "?active=true&revision=6"
        for auth in (reader, writer):
            assert (await admin.post(decision, json={"action": "通过"}, headers=auth)).status_code == 401
            assert (await admin.put(selection, headers=auth)).status_code == 401
        assert (await viewer.post(decision, json={"action": "意见", "message": "越权"})).status_code == 403
        for client in (viewer, maker, producer):
            assert (await client.post(decision, json={"action": "通过"})).status_code == 403
        assert (await reviewer.post(decision, json={"action": "通过并采用"})).status_code == 403
        event = (await reviewer.post(decision, json={"action": "通过"})).raise_for_status().json()
        for client in (viewer, reviewer):
            assert (await client.put(selection)).status_code == 403
        (await maker.put(selection)).raise_for_status()
        audit = (await producer.get(log)).raise_for_status()
        assert "Bearer" not in audit.text and writer["Authorization"][7:] not in audit.text
        entries = audit.json()
        assert sum(e["action"] == "变更签发资格" for e in entries) == 1
        assert entries[0]["action"] == "工作采用" and entries[0]["actor_id"] == mid
        assert entries[0]["details"]["version"] == version
        assert entries[1]["details"]["event"] == event["event_id"]
        assert entries[2]["actor_id"] == pid and entries[2]["details"]["key_id"]
        assert (await admin.get(log, params={"before": entries[0]["id"]})).json() == entries[1:]
        (await admin.put(grant, json={"role": "只读"})).raise_for_status()
        assert (await producer.get("/api/v1/session")).json()["sign_projects"] == []
        for auth in (reader, writer):
            assert (await producer.get(target, headers=auth)).status_code == 401
        assert (await producer.get(log)).status_code == 403
        assert (await admin.get(log)).json()[0]["details"]["was_signer"]


async def test_personal_approval_is_recorded_and_team_review_is_independent(production):
    admin, project, _, (shot, _) = production
    version = (await upload(admin, shot, 3)).raise_for_status().json()["version"]
    route = shot + "/versions/" + version + "/reviews?revision="
    (await admin.post(route + "4", json={"action": "通过"})).raise_for_status()
    assert (await admin.get(project + "/activity")).json()[0]["details"]["personal"]
    async with member(admin, project, "审核") as (reviewer, _):
        blocked = (await admin.get(project + "/reviews")).json()["shots"][0]["videos"][0]
        assert blocked["self_review_blocked"]
        assert (await admin.post(route + "5", json={"action": "通过并采用"})).status_code == 403
        (await reviewer.post(route + "5", json={"action": "退回返工", "message": "重新核对"})).raise_for_status()
        assert (await admin.post(route + "6", json={"action": "撤回返工", "message": "自行撤回"})).status_code == 403
