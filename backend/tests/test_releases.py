"""C04 and C05, including release races, storage tampering, receipts and scoped roles."""

import csv
import io
import json
import wave
from hashlib import sha256
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import select
from test_assignments import post, upload
from test_concurrent_reviews import review, shots, versions
from test_inputs import catalog
from test_library import api_key

from app.demo_files import BUNDLE
from app.models import ReleaseSource
from app.operations import collect

pytest_plugins = ["test_library", "test_concurrent_reviews"]
pytestmark = pytest.mark.anyio


async def ok(response):
    r = await response
    assert r.is_success, r.text[:240]
    return r.json()


def request(scope, preflight, reason=""):
    return {**scope, "token": preflight["token"], "reason": reason, "request_id": str(uuid4())}


def wav(seconds):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", "NONE"))
        w.writeframes(bytes(seconds * 16000))
    return {"file": ("sync.wav", buf.getvalue(), "audio/wav")}


async def approve(admin, shot, revision):
    v = (await ok(upload(admin, shot, revision)))["version"]
    await post(admin, shot + f"/versions/{v}/reviews?revision={revision + 1}", action="通过并采用")
    return v


async def test_preflight_requires_audio_and_freezes_the_actual_files(production, library):
    admin, project, other, (a, b) = production
    url = project + "/releases"
    board = a.split("/")[-3]
    scope = {"board": board, "audio": "separate"}
    pre = url + "/preview"
    assert (await admin.post(other + "/releases/preview", json=scope)).status_code == 404
    await approve(admin, a, 3)
    await approve(admin, b, 5)
    default = await ok(admin.post(pre, json={"board": board}))
    assert all("缺少原声音轨或独立音频" in row["errors"] for row in default["rows"])
    bad = await ok(admin.post(pre, json=scope))
    assert (await admin.post(url, json=request(scope, bad, "检查缺件"))).status_code == 409
    await ok(admin.post(a + "/versions?revision=7&slot=audio", files=wav(2)))
    await ok(admin.post(b + "/versions?revision=8&slot=audio", files=wav(1)))
    ready = await ok(admin.post(pre, json=scope))
    assert not any(r["errors"] for r in ready["rows"]), ready
    assert ready["rows"][0]["video"]["fps"] == "24"
    assert ready["rows"][0]["audio"]["tracks"][0]["sample_rate"] == 8000
    assert (await admin.post(url, json=request(scope, ready))).status_code == 422
    payload = request(scope, ready, "单人项目代办")
    result = await ok(admin.post(url, json=payload))
    assert result["code"] == "D001" and result["count"] == 2
    assert await ok(admin.post(url, json=payload)) == result
    assert (await admin.post(url, json={**payload, "reason": "另一申请"})).status_code == 409
    link = url + "/" + result["id"]
    original = (await admin.get(link + "/manifest.json")).raise_for_status().content
    assert sha256(original).hexdigest() == result["digest"]
    manifest = json.loads(original)
    assert manifest["rows"][1]["timeline_in"] == 48 and manifest["rows"][1]["timeline_out_exclusive"] == 72
    assert manifest["emergency"] and manifest["reason"] == "单人项目代办"
    assert (await admin.get(other + "/releases/" + result["id"])).status_code == 404
    assert (await admin.get(link + "/package.zip?delta=true")).status_code == 409

    async def contents(path):
        resp = await admin.get(link + path)
        assert resp.is_success
        with ZipFile(io.BytesIO(resp.content)) as z:
            return {k: z.read(k) for k in z.namelist()}

    original_zip = (await admin.get(link + "/package.zip")).raise_for_status().content
    all_files = await contents("/package.zip")
    csv_rows = list(csv.DictReader(io.StringIO(all_files["manifest.csv"].decode("utf-8-sig"))))
    assert [row["source_out_exclusive"] for row in csv_rows] == ["48", "", "24", ""]
    assert csv_rows[2]["timeline_in"] == "48" and csv_rows[2]["timeline_out_exclusive"] == "72"
    assert (
        all_files["manifest.json"] == original
        and all_files["manifest.csv"] == (await admin.get(link + "/manifest.csv")).content
    )
    for row in manifest["rows"]:
        for slot in ("audio", "video"):
            info = row[slot]
            assert sha256(all_files[info["filename"]]).hexdigest() == info["sha256"]
    aid = manifest["rows"][0]["video"]["asset_id"]
    assert (await admin.get(link + "/files/" + str(uuid4()))).status_code == 404
    received = await admin.get(link + "/files/" + aid, headers={"Range": "bytes=0-47"})
    assert received.status_code == 206 and received.content == (BUNDLE / "train.mp4").read_bytes()[:48]
    _, db = library
    assert db.scalar(select(ReleaseSource.asset_id).where(ReleaseSource.asset_id == UUID(aid)))
    assert not collect(db, UUID(aid))
    changes = {**scope, "base_id": result["id"]}
    before = await ok(admin.post(pre, json=changes))
    await ok(admin.put(a + "?revision=9", json={"镜号": "A10", "场": "S", "动作": "敲门", "净帧": 48}))
    await ok(admin.put(b + "/position?revision=10&action=earlier"))
    await approve(admin, b, 11)
    assert (await admin.post(url, json=request(changes, before, "旧预览"))).status_code == 409
    assert (await admin.get(link + "/manifest.json")).content == original
    assert (await admin.get(link + "/package.zip")).raise_for_status().content == original_zip
    after = await ok(admin.post(pre, json=changes))
    assert after["delta"]["metadata"] == ["A10"] and after["delta"]["changed"] == ["B"]
    second = await ok(admin.post(url, json=request(changes, after, "替换一镜")))
    assert second["code"] == "D002"
    link = url + "/" + second["id"]
    patch = await contents("/package.zip?delta=true")
    assert set(patch) == {
        "manifest.sha256",
        "manifest.json",
        "manifest.csv",
        "delta.json",
        after["rows"][0]["video"]["filename"],
    }
    assert json.loads(patch["delta.json"]) == after["delta"]
    await ok(admin.put(project + "/planning/required", json={"shot_ids": [b.split("/")[-1]], "required": False}))
    remove = await ok(admin.post(pre, json={**scope, "base_id": second["id"]}))
    assert remove["delta"]["removed"] == ["B"] and not remove["delta"]["files"]
    assert remove["delta"]["metadata"] == ["A10"]
    third = await ok(admin.post(url, json=request({**scope, "base_id": second["id"]}, remove, "缩减")))
    await ok(admin.put(project + "/planning/required", json={"shot_ids": [b.split("/")[-1]], "required": True}))
    add = await ok(admin.post(pre, json={**scope, "base_id": third["id"]}))
    assert add["delta"]["added"] == ["B"] and len(add["delta"]["files"]) == 2


async def ready_demo(room):
    crew, project, _race = room
    admin = crew["管理员"]
    records = await shots(admin, project)
    keep = next(s for s in records.values() if any(v["active"] for v in s["videos"]))
    await ok(
        admin.put(
            project + "/planning/required",
            json={"shot_ids": [s["id"] for s in records.values() if s != keep], "required": False},
        )
    )
    uid = (await ok(crew["制片"].get("/api/v1/session")))["user"]["id"]
    return keep, project + "/members/" + uid, {"board": keep["board"], "audio": "optional"}


async def test_concurrent_signing_receipt_verification_and_withdrawal(room):
    from app.episodes import media_dir

    crew, project, race = room
    admin, producer, maker = crew["管理员"], crew["制片"], crew["制作"]
    _, member, scope = await ready_demo(room)
    url = project + "/releases"
    pre = await ok(admin.post(url + "/preview", json=scope))
    data = request(scope, pre)
    for role in ("只读", "制作", "审核", "制片"):
        assert (await crew[role].post(url, json=data)).status_code == 403
    await ok(admin.put(member, json={"role": "制片", "can_sign": True}))
    assert (await ok(producer.get(url)))["can_sign"]
    for access in ("read", "deliver"):
        auth = await api_key(producer, project, access)
        assert (await producer.post(url, json=data, headers=auth)).status_code == 401
    v1, v2 = await race(producer.post(url, json=data), admin.post(url, json=request(scope, pre, "竞争")))
    assert sorted([v1.status_code, v2.status_code]) == [200, 409]
    result = (v1 if v1.is_success else v2).json()
    assert result["code"] == "D001"
    assert len((await ok(admin.get(url)))["releases"]) == 1
    detail = url + "/" + result["id"]
    receipt = {"digest": result["digest"]}
    assert (await crew["只读"].post(detail + "/receive", json=receipt)).status_code == 403
    assert (await crew["只读"].post(detail + "/verify")).status_code == 403
    assert (await maker.post(detail + "/receive", json={"digest": "0" * 64})).status_code == 409
    assert (await ok(maker.post(detail + "/receive", json=receipt)))["received"]
    assert (await ok(maker.post(detail + "/receive", json=receipt)))["receivers"] == 1

    async def progress():
        return (await ok(admin.get("/api/v1/desk")))["progress"]["delivery"]

    assert await progress() == {"done": 1, "total": 1}
    folder = media_dir() / scope["board"]
    sha = pre["rows"][0]["video"]["sha256"]
    path = next(p for p in folder.glob("*.mp4") if sha256(p.read_bytes()).hexdigest() == sha)
    original = path.read_bytes()
    path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    assert (await admin.get(detail + "/package.zip")).status_code == 409
    assert (await producer.post(detail + "/receive", json=receipt)).status_code == 409
    assert (await ok(admin.get(detail)))["invalid"]
    assert await progress() == {"done": 0, "total": 1}
    assert not (await ok(admin.post(detail + "/verify")))["ok"]
    path.write_bytes(original)
    assert (await ok(admin.post(detail + "/verify")))["ok"]
    assert await progress() == {"done": 1, "total": 1}
    await ok(admin.put(member, json={"role": "制片", "can_sign": False}))
    assert (await producer.post(detail + "/void", json={"reason": "撤权后"})).status_code == 403
    assert (await admin.post(detail + "/void", json={"reason": " "})).status_code == 422
    assert (await ok(admin.post(detail + "/void", json={"reason": "镜序需要调整"})))["voided"]
    assert (await maker.get(detail + "/package.zip")).status_code == 409
    assert (await maker.post(detail + "/receive", json=receipt)).status_code == 409
    assert (await maker.get(detail + "/manifest.json")).is_success
    assert await progress() == {"done": 0, "total": 1}
    assert len((await ok(maker.get(detail)))["receipts"]) == 1
    assert any("废止交付" in n["body"] and result["id"] in n["url"] for n in await ok(maker.get("/api/v1/notices")))
    assert (await admin.delete("/api/v1/demo/" + project.split("/")[-1])).is_success


async def test_reopened_issues_and_explicit_return_of_a_released_take(room):
    crew, project, _ = room
    admin, reviewer, maker = crew["管理员"], crew["审核"], crew["制作"]
    target, _, scope = await ready_demo(room)
    url = project + "/releases"
    pre = await ok(admin.post(url + "/preview", json=scope))
    signed = await ok(admin.post(url, json=request(scope, pre, "单镜签发")))
    link = url + "/" + signed["id"]
    await ok(maker.post(link + "/receive", json={"digest": signed["digest"]}))

    async def current():
        return (await shots(admin, project))[target["code"]]

    v = pre["rows"][0]["video"]["version_id"]
    await ok(review(reviewer, await current(), "意见", version=v, blocking=True, message="画面抖动"))
    blocked = await ok(admin.post(url + "/preview", json=scope))
    assert "仍有未复核的阻塞问题" in blocked["rows"][0]["errors"]
    assert (await admin.post(url, json=request(scope, blocked, "带阻塞"))).status_code == 409
    shot = await current()
    assert (await maker.put(f"{versions(shot)}/{v}?revision={shot['revision']}&active=true")).status_code == 409
    assert (await ok(maker.get(link)))["warnings"]
    await ok(review(reviewer, await current(), "退回返工", version=v, message="重新制作"))
    assert (await ok(maker.get(link)))["invalid"]
    assert (await maker.post(link + "/receive", json={"digest": signed["digest"]})).status_code == 409
    assert any("签发原片已退回" in n["body"] for n in await ok(maker.get("/api/v1/notices")))


async def test_short_audio_and_unselected_required_reference_hold_release(production):
    admin, project, _, (a, b) = production
    url = project + "/releases"
    scope = {"board": a.split("/")[-3], "audio": "optional"}
    await approve(admin, a, 3)
    await approve(admin, b, 5)
    await ok(admin.post(a + "/versions?revision=7&slot=audio", files=wav(1)))
    pre = await ok(admin.post(url + "/preview", json=scope))
    assert pre["rows"][0]["errors"] == ["独立音频时长不足"]
    item = await catalog(admin, project, "站台")
    owner = (await ok(admin.get("/api/v1/session")))["user"]["id"]
    plan = {"mode": "必需", "shot_revision": 3, "items": [{"resource_id": item["id"], "owner_id": owner}]}
    await ok(admin.put(project + "/inputs/shots/" + b.split("/")[-1], json=plan))
    pre = await ok(admin.post(url + "/preview", json=scope))
    assert "缺少必需参考图" in pre["rows"][1]["errors"]
    assert (await admin.post(url, json=request(scope, pre, "检查时长与参考"))).status_code == 409
