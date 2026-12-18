"""A returned task stays in the new owner's correction queue across ordinary edits."""

import pytest
from test_assignments import member, post

pytest_plugins = ["test_library"]
pytestmark = pytest.mark.anyio


async def test_return_survives_reassignment_and_resets_after_reopening(production):
    admin, project, _, _ = production
    async with member(admin, project, "审核") as (reviewer, uid):
        aid = (await admin.get("/api/v1/session")).json()["user"]["id"]
        payload = {"title": "镜头连续性", "stage": "审核", "owner_id": aid}
        tid = await post(admin, project + "/tasks", **payload)
        target = project + "/tasks/" + tid
        route = target + "/actions?revision="

        async def view(client):
            data = (await client.get("/api/v1/desk")).raise_for_status().json()
            return next(row for row in data["tasks"] if row["id"] == tid)

        await post(admin, route + "1", action="开始制作")
        await post(admin, route + "2", action="提交验收")
        await post(admin, route + "3", action="退回修改", message="核对转场")
        assert (await view(admin))["returned"]
        await post(admin, target + "/assign?revision=4", owner_id=uid)
        row = await view(reviewer)
        assert row["mine"] and row["returned"] and row["owner_name"] == "审核"
        payload.update(owner_id=uid, details="特别注意环境音")
        (await admin.put(target + "?revision=5", json=payload)).raise_for_status()
        assert (await view(reviewer))["returned"]
        await post(admin, route + "6", action="取消任务", message="暂缓")
        await post(admin, route + "7", action="重新打开")
        assert not (await view(reviewer))["returned"]
        await post(reviewer, route + "8", action="开始制作")
        assert not (await view(reviewer))["returned"]
        (await admin.put(project + "/members/" + uid, json={"role": None})).raise_for_status()
        row = await view(admin)
        assert row["needs_assignment"] and row["owner_name"] is None
