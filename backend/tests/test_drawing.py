"""Check the actual DB round-trip, validation and idempotency of a visual note."""

from uuid import uuid4

import pytest
from test_concurrent_reviews import review, shots

pytest_plugins = ["test_concurrent_reviews"]
pytestmark = pytest.mark.anyio

CIRCLE = {"tool": "ellipse", "color": "mint", "points": [[0.25, 0.5], [0.35, 0.6]]}


async def test_drawing_belongs_to_one_take_and_one_time(room):
    crew, project, _ = room
    director = crew["审核"]
    shot = (await shots(director, project))["B03"]
    body = {
        "message": "眼神偏右",
        "drawing": {"strokes": [CIRCLE, {"tool": "pen", "color": "amber", "points": [[0, 0], [1, 1]]}]},
        "time_ms": 1000,
        "request_id": str(uuid4()),
    }
    a, b = [v["id"] for v in shot["videos"]]
    saved = (await review(director, shot, "意见", version=a, **body)).raise_for_status().json()
    replay = (await review(director, shot, "意见", version=a, **body)).raise_for_status().json()
    assert saved["event_id"] == replay["event_id"] and replay["replayed"]
    assert (await review(director, shot, "意见", version=b, **body)).status_code == 409
    for change in ({"drawing": None}, {"drawing": {"strokes": [CIRCLE]}}, {"time_ms": 1001}):
        assert (await review(director, shot, "意见", version=a, **{**body, **change})).status_code == 409
    view = (await shots(crew["只读"], project))["B03"]
    events = [(v["id"], e) for v in view["videos"] for e in v["events"] if e["drawing"]]
    assert len(events) == 1 and events[0][0] == a
    assert all(events[0][1][field] == value for field, value in body.items())
    assert (await review(crew["只读"], shot, "意见", **body)).status_code == 403


async def test_missing_times_and_unsafe_drawings_are_rejected(room):
    crew, project, _ = room
    client = crew["审核"]
    shot = (await shots(client, project))["B03"]

    async def rejected(drawing, time=0):
        result = await review(client, shot, "意见", message="光线", drawing=drawing, time_ms=time)
        assert result.status_code == 422

    await rejected({"strokes": [CIRCLE]}, None)
    await rejected({"strokes": [CIRCLE]}, 5000)
    await rejected({"strokes": []})
    await rejected({"strokes": [CIRCLE] * 25})
    for patch in (
        {"tool": "svg"},
        {"color": "url(external)"},
        {"payload": "no extra attributes"},
        {"points": [[0, 0], [1, 1], [1, 0]]},
        {"points": [[0, 0], [0, 1]]},
        {"points": [[False, 0], [1, 1]]},
        {"points": [[-0.01, 0], [1, 1]]},
        {"points": [[0, 0], [1, 1.01]]},
        {"tool": "pen", "points": [[0, 0]] * 257},
    ):
        await rejected({"strokes": [{**CIRCLE, **patch}]})
