"""Phase B planning acceptance. Requests share no connection, including concurrent retries."""

from uuid import uuid4

import pytest

pytest_plugins = ["test_concurrent_reviews"]
pytestmark = pytest.mark.anyio


async def submit(client, route, **body):
    response = await client.post(route, json=body)
    assert response.is_success, (route, response.text)
    return response.json()


def confirm(payload, result, **changes):
    return {**payload, **changes, "request_id": str(uuid4()), "preview": result["preview"]}


@pytest.fixture
async def team(room):
    crew, other, race = room
    admin = crew["管理员"]
    created = await submit(admin, "/api/v1/projects", title="排产演练", first_episode="夜班")
    project = "/api/v1/projects/" + created["id"]
    ids = {}
    for role, member in crew.items():
        ids[role] = (await member.get("/api/v1/session")).json()["user"]["id"]
        if role != "管理员":
            (await admin.put(project + "/members/" + ids[role], json={"role": role})).raise_for_status()
    return crew, project, created["episode"], ids, race, other


async def list_tasks(client, project):
    response = (await client.get(project + "/tasks")).raise_for_status().json()
    return {t["id"]: t for t in response["tasks"]}


async def seed(client, project, board, count):
    route = project + "/planning/shots"
    payload = {"board_id": board, "scene": "SQ01", "scene_title": "候车室", "first": "B010", "step": 10, "count": count}
    peek = await submit(client, route, **payload)
    result = await submit(client, route, **confirm(payload, peek))
    return [row["id"] for row in result["rows"]]


def action(client, project, tid, revision, label):
    return client.post(
        project + f"/tasks/{tid}/actions?revision={revision}", json={"action": label, "message": "排产核对"}
    )


async def test_numbering_conflicts_replay_and_scopes(team):
    crew, project, board, _, race, other = team
    producer = crew["制片"]
    await submit(
        producer,
        f"/api/v1/episodes/{board}/shots?revision=1",
        场="SQ01",
        场次={"title": "候车室"},
        镜号="B020",
        净帧=96,
        动作="坐在第三排",
    )
    route = project + "/planning/shots"
    body = {"board_id": board, "scene": "SQ01", "first": "B010", "count": 3, "step": 10, "frames": 120}
    for role in ("审核", "只读", "制作"):
        assert (await crew[role].post(route, json=body)).status_code == 403
    assert (await producer.post(other + "/planning/shots", json=body)).status_code == 422
    for bad in ({"first": "ABC"}, {"count": 301}, {"step": 0}, {"first": "9" * 32}):
        assert (await producer.post(route, json={**body, **bad})).status_code == 422
    assert (await producer.post(route, json={**body, "scene_title": "出现同场号"})).status_code == 409
    peek = await submit(producer, route, **body)
    assert peek["existing"] == 1 and peek["created"] == 2
    assert [r["code"] for r in peek["rows"]] == ["B010", "B020", "B030"]
    conflict = peek["rows"][1]
    assert conflict["existing"] and conflict["id"]
    assert (await producer.post(route, json=confirm(body, peek))).status_code == 409
    assert (await producer.post(route, json=confirm(body, peek, skip_existing=True, frames=121))).status_code == 409
    request = confirm(body, peek, skip_existing=True)
    a, b = await race(producer.post(route, json=request), producer.post(route, json=request))
    assert a.raise_for_status().json() == b.raise_for_status().json()
    assert a.json()["rows"][1] == conflict and a.json()["created"] == 2
    assert (await producer.post(route, json={**request, "step": 11})).status_code == 409
    assert (await producer.post(route, json=confirm(body, peek, skip_existing=True))).status_code == 409
    latest = await submit(producer, route, **body)
    assert latest["existing"] == 3 and latest["created"] == 0
    timeline = (await producer.get(f"/api/v1/boards/{board}")).raise_for_status().json()
    assert timeline["revision"] == 3
    assert [s["镜号"] for s in timeline["rows"]] == ["B010", "B020", "B030"]
    assert [s["净帧"] for s in timeline["rows"]] == [120, 96, 120]
    assert timeline["rows"][1]["动作"] == "坐在第三排" and timeline["rows"][1]["id"] == conflict["id"]
    assert (await list_tasks(producer, project)) == {}
    assert sum(e["action"] == "批量建镜" for e in (await producer.get(project + "/activity")).json()) == 1


async def test_only_missing_and_live_input_readiness(team):
    crew, project, board, ids, race, _ = team
    producer, creator = crew["制片"], crew["制作"]
    shots = await seed(producer, project, board, 13)
    route = project + "/planning/tasks"
    first = {"shot_ids": shots[:3], "stage": "视频", "owner_id": ids["制片"], "check_inputs": False}
    result = await submit(producer, route, **first)
    await submit(producer, route, **confirm(first, result))
    for sid in shots[3:10]:
        (
            await producer.put(project + "/inputs/shots/" + sid, json={"shot_revision": 1, "mode": "免资产"})
        ).raise_for_status()
    body = {
        "shot_ids": shots[:12],
        "stage": "视频",
        "owner_id": ids["制作"],
        "start_date": "2026-12-15",
        "due": "2026-12-20",
    }
    assert (await creator.post(route, json=body)).status_code == 403
    for bad in ({"due": "2026-12-13"}, {"shot_ids": [shots[0]] * 2}, {"owner_id": ids["审核"]}):
        assert (await producer.post(route, json={**body, **bad})).status_code == 422
    peek = await submit(producer, route, **body)
    assert [peek[k] for k in ("ready", "blocked", "existing", "created")] == [7, 2, 3, 9]
    assert len(await list_tasks(creator, project)) == 3
    request = confirm(body, peek)
    a, b = await race(producer.post(route, json=request), producer.post(route, json=request))
    assert a.raise_for_status().json() == b.raise_for_status().json()
    assert (await producer.post(route, json=confirm(body, peek))).status_code == 409
    assert (await submit(producer, route, **body))["created"] == 0
    after = await list_tasks(creator, project)
    assert len(after) == 12 and {t["shot_id"] for t in after.values()} == set(shots[:12])
    assert sum(t["owner_id"] == ids["制片"] for t in after.values()) == 3
    mine = [t for t in after.values() if t["owner_id"] == ids["制作"]]
    assert len(mine) == 9 and all(t["check_inputs"] and t["start_date"] == body["start_date"] for t in mine)
    assert sum(bool(t["blockers"]) for t in mine) == 2
    notices = (await creator.get("/api/v1/notices")).json()
    assert len([n for n in notices if "批量派工" in n["body"]]) == 1
    blocked = next(t for t in mine if t["blockers"])
    assert (await action(creator, project, blocked["id"], 1, "开始制作")).status_code == 409
    waiver = project + "/inputs/shots/" + blocked["shot_id"] + "/waiver"
    await submit(producer, waiver, shot_revision=1, reason="先出机位预演")
    (await action(creator, project, blocked["id"], 1, "开始制作")).raise_for_status()
    await submit(producer, project + f"/tasks/{blocked['id']}/assign?revision=2", owner_id=ids["制片"])
    updated = (await list_tasks(creator, project))[blocked["id"]]
    assert updated["owner_id"] == ids["制片"] and not updated["blockers"]
    assert updated["history"][1]["actor_id"] == ids["制作"]
    required = project + "/planning/required"
    update = {"shot_ids": shots[11:], "required": False}
    assert (await creator.put(required, json=update)).status_code == 403
    assert (await producer.put(required, json=update)).json()["updated"] == 2
    board = (await creator.get(project + "/tasks")).json()["episodes"][0]
    assert sum(t["required"] for t in board["shots"]) == 11
    assert board["scenes"] == [{"code": "SQ01", "title": "候车室"}]


async def test_dependencies_are_live_and_cycle_safe(team):
    crew, project, board, ids, race, other = team
    producer = crew["制片"]
    shot = (await seed(producer, project, board, 1))[0]
    route = project + "/tasks"
    plan = {"owner_id": ids["制片"], "title": "核对", "stage": "分镜", "board_id": board, "shot_id": shot}
    a = (await submit(producer, route, **plan))["id"]
    b = (await submit(producer, route, **{**plan, "title": "布景", "stage": "资产"}))["id"]
    # Simultaneous opposite dependencies must never commit a cycle, even across different tasks.
    first, second = await race(
        *[producer.put(route + f"/{x}?revision=1", json={**plan, "prerequisites": [y]}) for x, y in ((a, b), (b, a))]
    )
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    dependent, prior = (a, b) if first.is_success else (b, a)
    assert (await action(producer, project, dependent, 2, "开始制作")).status_code == 409
    assert (
        await producer.put(route + f"/{prior}?revision=1", json={**plan, "prerequisites": [prior]})
    ).status_code == 409
    foreign = next(iter(await list_tasks(producer, other)))
    assert (await producer.post(route, json={**plan, "prerequisites": [foreign]})).status_code == 422
    assert (await producer.post(route, json={**plan, "prerequisite_stage": "分镜"})).status_code == 422
    for r, label in enumerate(("开始制作", "提交验收", "验收通过"), 1):
        (await action(producer, project, prior, r, label)).raise_for_status()
    (await action(producer, project, dependent, 2, "开始制作")).raise_for_status()
    (await action(producer, project, prior, 4, "重新打开")).raise_for_status()
    assert (await action(producer, project, dependent, 3, "提交验收")).status_code == 409
    # An older client editing the task title must not remove the prerequisites.
    (await producer.put(route + f"/{dependent}?revision=3", json=plan)).raise_for_status()
    assert (await list_tasks(producer, project))[dependent]["prerequisites"] == [prior]
    missing_plan = {**plan, "stage": "交付", "prerequisite_stage": "剪辑"}
    waiting = (await submit(producer, route, **missing_plan))["id"]
    assert (await list_tasks(producer, project))[waiting]["blockers"] == ["剪辑"]
    loop = {**plan, "stage": "剪辑", "prerequisite_stage": "交付"}
    assert (await producer.post(route, json=loop)).status_code == 409
    editing = (await submit(producer, route, **{**plan, "stage": "剪辑"}))["id"]
    for r, label in enumerate(("开始制作", "提交验收", "验收通过"), 1):
        (await action(producer, project, editing, r, label)).raise_for_status()
    for r, label in enumerate(("开始制作", "提交验收"), 1):
        (await action(producer, project, waiting, r, label)).raise_for_status()
    (await action(producer, project, editing, 4, "重新打开")).raise_for_status()
    assert (await action(producer, project, waiting, 3, "验收通过")).status_code == 409


async def test_downstream_owner_receives_only_changes_in_readiness(team):
    crew, project, _, ids, _, _ = team
    producer, maker = crew["制片"], crew["制作"]
    route = project + "/tasks"
    upstream = [
        (await submit(producer, route, owner_id=ids["制片"], title=title, stage="资产"))["id"]
        for title in ("角色", "场景")
    ]
    tid = (await submit(producer, route, owner_id=ids["制作"], title="后续合成", stage="剪辑", prerequisites=upstream))[
        "id"
    ]

    async def notices():
        rows = (await maker.get("/api/v1/notices")).raise_for_status().json()
        return [r["body"].split(" · ")[1] for r in rows if r["url"].endswith(tid)]

    for previous in upstream:
        assert await notices() == ["分配任务"]
        for rev, label in enumerate(("开始制作", "提交验收", "验收通过"), 1):
            (await action(producer, project, previous, rev, label)).raise_for_status()
    assert await notices() == ["前置条件已满足", "分配任务"]
    (await action(producer, project, upstream[0], 4, "重新打开")).raise_for_status()
    # An explicit prerequisite does not become satisfied by cancellation.
    (await action(producer, project, upstream[0], 5, "取消任务")).raise_for_status()
    assert await notices() == ["依赖变更，任务受阻", "前置条件已满足", "分配任务"]
    assert (await action(maker, project, tid, 1, "开始制作")).status_code == 409
