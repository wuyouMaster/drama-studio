"""The paginated web queue and the legacy full queue must expose the same project."""

import pytest
from test_concurrent_reviews import review

pytest_plugins = ["test_library", "test_concurrent_reviews"]
pytestmark = pytest.mark.anyio


async def test_review_pages_search_deep_link_and_scene(room):
    crew, project, _ = room
    client = crew["审核"]
    url = project + "/reviews"

    async def read(**params):
        return (await client.get(url, params=params)).raise_for_status().json()

    full = (await read())["shots"]
    expected = [(s["id"], v["id"]) for s in full for v in s["videos"]] + [
        (s["id"], None) for s in full if not s["videos"]
    ]
    actual = []
    for i in range(0, len(expected), 13):
        result = await read(page=i // 13, size=13)
        assert result["counts"]["all"] == len(expected)
        assert result["page"] == i // 13
        assert len(result["shots"]) <= 13
        assert {s["id"] for s in result["shots"]} == {s for s, v in result["entries"]}
        actual.extend(map(tuple, result["entries"]))
    assert len(expected) == len(actual) and set(expected) == set(actual)
    sid, vid = actual[-1]
    linked = await read(size=5, focus=sid, **({"version": vid} if vid else {}))
    assert linked["page"] == (len(expected) - 1) // 5 and [sid, vid] in linked["entries"]
    assert (await read(size=5, page=999999))["entries"] == linked["entries"]
    assert (await read(size=5, q="NoMatch_100%"))["entries"] == []
    b = next(s for s in full if s["number"] == 1 and s["code"] == "B03")
    (await review(client, b, "意见", message="look_100% 反光", blocking=True)).raise_for_status()
    hits = await read(size=1, q="LOOK_100%", state="blocked")
    assert hits["entries"] == [[b["id"], b["videos"][0]["id"]]]
    assert len(hits["shots"][0]["videos"]) == 2
    translated = await read(size=1, q="norm", labels="普通", state="blocked")
    assert translated["entries"] == hits["entries"]
    assert not (await read(size=1, q="norm", state="blocked"))["entries"]
    assert (await read(size=5, q="lookX100"))["entries"] == []
    scene = await read(scene=b["scene"], board=b["board"])
    assert [s["id"] for s in scene["shots"]] == [
        s["id"] for s in full if (s["board"], s["scene"]) == (b["board"], b["scene"])
    ]
    assert sum(item["count"] for item in scene["scenes"]) == len(full)
    assert (await client.get(url, params={"size": 1000})).status_code == 422


async def test_foreign_filters_never_expand_project_scope(production):
    admin, _, other, (a, _) = production
    board, sid = a.split("/")[-3::2]
    for params in ({"focus": sid, "size": 10}, {"board": board, "scene": "S"}, {"q": "A", "size": 1}):
        data = (await admin.get(other + "/reviews", params=params)).raise_for_status().json()
        assert not data["shots"] and not data.get("entries")
