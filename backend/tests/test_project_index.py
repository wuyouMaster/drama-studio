"""Cross-episode browsing must keep originals, versions and shared references distinct."""

from uuid import UUID, uuid4

import pytest
from test_assignments import member, post, upload

from app.demo_files import BUNDLE
from app.models import Asset, Board, Resource, Shot

pytest_plugins = ["test_library"]
pytestmark = pytest.mark.anyio


async def test_all_takes_and_project_access(production):
    admin, project, other, (a, b) = production
    image = (await upload(admin, a, 3, slot="S")).raise_for_status().json()["version"]
    old = (await upload(admin, a, 4)).raise_for_status().json()["version"]
    await post(admin, a + f"/versions/{old}/reviews?revision=5", action="通过并采用")
    new = (await upload(admin, a, 6)).raise_for_status().json()["version"]
    async with member(admin, project, "只读") as (reader, _):
        for route in ("/overview", "/materials"):
            assert (await reader.get(other + route)).status_code == 403
            assert not (await admin.get(other + route)).raise_for_status().json()["shots"]
        overview = (await reader.get(project + "/overview")).raise_for_status().json()
        first, empty = overview["shots"]
        assert first["versions"] == 3 and first["videos"] == 2
        assert first["review"] == "待审核" and first["adopted"]
        assert not first["end"] and first["sceneTitle"] == "门前"
        assert empty["id"] == b.split("/")[-1] and not empty["versions"]
        data = (await reader.get(project + "/materials")).raise_for_status().json()
        items = {item["id"]: item for item in data["items"]}
        assert set(items) == {image, old, new}
        assert items[old]["active"] and not items[new]["active"]
        assert items[image]["preview"] == first["start"] != items[image]["url"]
        assert (await reader.get(items[image]["url"])).content == (BUNDLE / "train.webp").read_bytes()


async def test_one_photo_linked_to_same_code_in_two_episodes(production):
    admin, project, _, (a, _) = production
    second = await post(admin, project + "/episodes", title="相逢", number=2)
    ep = "/api/v1/episodes/" + second
    await post(admin, ep + "/shots?revision=1", 镜号="A", 场="S", 场次={"title": "窗边"}, 动作="起身", 净帧=72)
    original = (BUNDLE / "train.webp").read_bytes()
    result = await admin.post(
        project + "/resources",
        data={"metadata": '{"name":"列车","kind":"场景"}'},
        files={"image": ("train.webp", original)},
    )
    rid = result.raise_for_status().json()["id"]
    shots = (await admin.get(project + "/overview")).raise_for_status().json()["shots"]
    assert [s["code"] for s in shots] == ["A", "B", "A"]
    one, two = shots[0]["id"], shots[2]["id"]
    for path, revision in [(a, 3), (ep + "/shots/" + two, 2)]:
        (await admin.put(path + f"/resources?revision={revision}", json={"ids": [rid]})).raise_for_status()
    url = project + "/materials"
    (photo,) = (await admin.get(url)).raise_for_status().json()["items"]
    assert photo["shots"] == [one, two] and photo["resource"] == rid
    assert (await admin.get(photo["url"])).content == original
    (await admin.put(ep + "/archive?revision=3&archived=true")).raise_for_status()
    data = (await admin.get(url)).raise_for_status().json()
    assert len(data["episodes"]) == 1 and len(data["shots"]) == 2
    assert data["items"][0]["shot"] == one and "shots" not in data["items"][0]


async def test_frozen_workflow_uses_import_identity_after_rename(production, library, tmp_path):
    admin, project, other, (a, _) = production
    _, db = library
    original, foreign = uuid4().hex, uuid4().hex
    source, workflow, document, hidden = uuid4(), uuid4(), uuid4(), uuid4()
    docs = [
        {"asset": str(document), "label": "逐镜表"},
        {"asset": str(hidden), "label": "不可见"},
        {"asset": "invalid", "label": "不可见"},
    ]
    for bid, url in [(original, project), (foreign, other)]:
        db.add(
            Board(
                id=bid, project_id=url.split("/")[-1], subtitle="原稿", root=str(tmp_path), settings={"documents": docs}
            )
        )
    db.flush()
    db.add(
        Resource(
            project_id=project.split("/")[-1],
            code="C1",
            kind="人物",
            name="旧参考",
            description="",
            continuity="",
            photos=[{"id": str(uuid4()), "board": foreign, "name": "不可见", "path": "foreign.png"}],
        )
    )
    db.add(Shot(id=source, board_id=original, code="A", position=0, info={"工作流": str(workflow)}))
    for uid, board, name in [
        (document, original, "sheet.csv"),
        (workflow, original, "graph.json"),
        (hidden, foreign, "foreign.csv"),
    ]:
        db.add(Asset(id=uid, board_id=board, path="private/" + name))
    draft = db.get(Shot, UUID(a.split("/")[-1]))
    draft.info = {**draft.info, "importedId": str(source), "工作流": str(workflow)}
    db.commit()
    edit = {"镜号": "X", "场": "S", "动作": "离开", "净帧": 48, "H3提示": "不要返回此字段"}
    (await admin.put(a + "?revision=3", json=edit)).raise_for_status()
    result = (await admin.get(project + "/materials")).raise_for_status()
    assert all(s not in result.text for s in ("private", "foreign.csv", "不可见", "不要返回此字段"))
    data = result.json()
    assert [s["code"] for s in data["shots"]] == ["X", "B"]
    items = {item["name"]: item for item in data["items"]}
    assert set(items) == {"sheet.csv", "graph.json"}
    assert items["sheet.csv"]["kind"] == "document"
    assert items["graph.json"]["kind"] == "workflow" and items["graph.json"]["code"] == "X"
    assert items["graph.json"]["shot"] == a.split("/")[-1]
