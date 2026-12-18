"""E01–03. Use ordinary HTTP sessions, real video processing, and independent recipients."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_assignments import member, plan, post, tasks, upload
from test_inputs import catalog, release
from test_library import AI, api_key

from app import playback
from app.demo_files import BUNDLE
from app.main import app
from app.models import ExternalShare, MediaVersion, ReviewEvent, ReviewIssue

pytest_plugins = ["test_library"]
pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def credentials(monkeypatch, tmp_path):
    monkeypatch.setenv("STUDIO_EXTERNAL_SHARING", "1")
    monkeypatch.setenv("STUDIO_SHARE_DIR", str(tmp_path / "access"))


def browser():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def publish(admin, project, **body):
    response = await admin.post(project + "/shares", json={"title": "第 1 集", "recipient": "甲组", **body})
    assert response.status_code == 201, response.text
    return response.json()


def link(invite):
    return "/api/v1/guest/" + invite["id"]


async def enter(visitor, invite):
    url = link(invite)
    opened = await visitor.post(url + "/open", json={"token": invite["token"]})
    assert opened.is_success, opened.text
    assert "HttpOnly" in opened.headers["set-cookie"]
    detail = (await visitor.get(url)).raise_for_status()
    assert "no-store" in detail.headers["cache-control"]
    return detail.json()


async def denied(visitor, invite, *paths):
    url = link(invite)
    for p in (url, *paths):
        res = await visitor.get(p, headers={"range": "bytes=0-5"})
        assert res.status_code == 404 and "no-store" in res.headers["cache-control"], p
    assert (await visitor.post(url + "/open", json={"token": invite["token"]})).status_code == 404


async def test_vendor_inputs_reassignment_and_delivery(production, library):
    admin, project, other, (a, b) = production
    uid = (await admin.get("/api/v1/session")).json()["user"]["id"]
    item = await catalog(admin, project, "站台")
    await release(admin, project, item, 0)
    ref = item["photos"][0]["id"]
    line = {"resource_id": item["id"], "owner_id": uid, "photo_id": ref}
    url = project + "/inputs/shots/" + a.split("/")[-1]
    (await admin.put(url, json={"mode": "必需", "shot_revision": 1, "items": [line]})).raise_for_status()
    one = await post(admin, project + "/tasks", **plan(uid, a))
    two = await post(admin, project + "/tasks", **{**plan(uid, b), "title": "乙组片尾"})
    first = {"id": one, "revision": 1, "refs": [ref]}
    second = {"id": two, "revision": 1}
    form = {"kind": "vendor", "title": "测试", "recipient": "A", "tasks": [first]}
    assert (await admin.post(other + "/shares", json=form)).status_code == 422
    foreign = {**second, "refs": [ref]}
    assert (await admin.post(project + "/shares", json={**form, "tasks": [foreign]})).status_code == 422
    alpha = await publish(admin, project, kind="vendor", tasks=[first], download=True)
    assert (await admin.post(project + "/shares", json=form)).status_code == 409
    beta = await publish(admin, project, kind="vendor", tasks=[second], recipient="乙组")
    async with browser() as x, browser() as y:
        av = await enter(x, alpha)
        bv = await enter(y, beta)
        assert all(h not in str(av) for h in [one, two, uid, ref, item["id"], "乙组", "train.webp"])
        assert all(h not in str(bv) for h in ["站台", "甲组", ref])
        root = link(alpha) + "/items/" + av["items"][0]["id"]
        photo = root + "/refs/" + av["items"][0]["refs"][0]["id"]
        original = photo + "?download=true"
        assert (await x.get(photo)).headers["content-type"] == "image/jpeg"
        assert (await x.get(original)).content == (BUNDLE / "train.webp").read_bytes()
        assert (await y.get(original)).status_code == 404
        assert (await x.get(link(beta))).status_code == 404
        assert (await x.post(link(beta) + "/open", json={"token": alpha["token"]})).status_code == 404
        for path in [
            project + "/tasks",
            project + "/shares",
            project + "/resources?search=站台",
            f"/api/v1/resources/{item['id']}/photos/{ref}",
            "/api/v1/notices",
            "/api/v1/projects",
        ]:
            assert (await x.get(path)).status_code == 401, path
        cross = link(beta) + "/items/" + bv["items"][0]["id"] + "/deliver"
        assert (await x.post(cross)).status_code == 404
        assert (await x.get(root + "/preview.mp4")).status_code == 404
        route = project + "/shares/" + alpha["id"] + "/reassign"
        new = (await admin.post(route, json={"recipient": "丙组", "reason": "换组"})).raise_for_status().json()
        await denied(x, alpha, photo, original)
        assert (await x.post(root + "/deliver")).status_code == 404
        replacement = await enter(x, new)
        assert replacement["recipient"] == "丙组"
        deliver = link(new) + "/items/" + replacement["items"][0]["id"] + "/deliver"
        files = {"video": ("take.mp4", (BUNDLE / "train.mp4").read_bytes())}
        body = {"note": "调色完成", "request_id": str(uuid4())}
        result = await x.post(deliver, files=files, data=body)
        assert result.status_code == 201, result.text
        assert result.json() == {"number": 1}
        assert (await x.post(deliver, files=files, data=body)).json() == result.json()
        assert (await x.post(deliver, files=files, data={**body, "note": "其他"})).status_code == 409
        assert (await x.get(link(new))).json()["items"][0]["delivered"] == 1
        jobs = await tasks(admin, project)
        assert jobs[one]["status"] == "待验收" and jobs[two]["status"] == "待开始"
        video = library[1].get(MediaVersion, UUID(jobs[one]["delivery"]["id"]))
        assert video.review == "待审核" and not video.active and video.origin["share_id"] == new["id"]
        assert video.origin["references"][0]["photo_id"] == ref
        assert str(video.uploader_id) == uid
        await post(admin, project + f"/tasks/{two}/actions?revision=1", action="开始制作")
        await denied(y, beta)


@pytest.fixture
async def clients(production, library, monkeypatch):
    admin, project, _, (a, _) = production
    ids = [(await upload(admin, a, r)).raise_for_status().json()["version"] for r in (3, 4)]
    _, db = library
    route = project + "/shares"
    form = {"kind": "client", "title": "试片", "recipient": "A", "versions": ids[:1]}
    assert (await admin.post(route, json=form)).status_code == 409
    monkeypatch.setattr(playback, "Session", lambda _: Session(db.get_bind(), join_transaction_mode="create_savepoint"))
    monkeypatch.setattr(playback, "select", lambda m: select(m).where(m.id.in_([UUID(x) for x in ids])))
    assert playback.process_one() and playback.process_one()
    assert (await admin.post(route, json={**form, "download": True})).status_code == 422
    alpha = await publish(admin, project, kind="client", versions=ids[:1])
    beta = await publish(admin, project, kind="client", versions=ids[1:], recipient="乙组", comment=True)
    return alpha, beta, ids


async def test_client_fixed_takes_and_moderated_annotations(production, library, clients):
    admin, project, _, (a, _) = production
    alpha, beta, ids = clients
    (await upload(admin, a, 5)).raise_for_status()
    async with browser() as x, browser() as y:
        av = await enter(x, alpha)
        bv = await enter(y, beta)
        assert [i["number"] for i in av["items"]] == [1] and [i["number"] for i in bv["items"]] == [2]
        assert not av["download"] and not av["comment"] and bv["comment"]
        remaining = datetime.fromisoformat(av["expires"]) - datetime.now(UTC)
        assert timedelta(days=6, hours=23) < remaining <= timedelta(days=7)
        assert all(value not in str(av) for value in [*ids, "train.mp4", "调整光线", "乙组", project])
        assert (await x.get(link(beta))).status_code == 404
        assert (await x.get(f"/api/v1/versions/{ids[0]}/hls/master.m3u8")).status_code == 401
        ax = link(alpha) + "/items/" + av["items"][0]["id"]
        by = link(beta) + "/items/" + bv["items"][0]["id"]
        assert (await x.get(by + "/poster")).status_code == 404
        assert (await x.post(ax + "/deliver")).status_code == 404
        draw = {"strokes": [{"tool": "ellipse", "color": "mint", "points": [[0.12, 0.32], [0.25, 0.42]]}]}
        body = {"request_id": str(uuid4()), "message": "右眼", "time_ms": 150, "drawing": draw}
        assert (await x.post(ax + "/notes", json=body)).status_code == 403
        for value in [None, -1, 999999]:
            assert (await y.post(by + "/notes", json={**body, "time_ms": value})).status_code == 422
        nid = await post(y, by + "/notes", **body)
        assert await post(y, by + "/notes", **body) == nid
        headers = await api_key(admin, project, "read")
        brief = AI + "/shots/" + a.split("/")[-1]
        assert (await admin.get(brief, headers=headers)).json()["feedback"] == []
        assert (await admin.get(project + "/shares", headers=headers)).status_code == 401
        assert (await y.post(by + "/notes", json={**body, "message": "左眼"})).status_code == 409
        notes = project + f"/shares/{beta['id']}/notes/{nid}/convert"
        data = {"message": "内部补光", "blocking": True}
        assert (await y.post(notes, json=data)).status_code == 401
        resp = (await admin.post(notes, json=data)).raise_for_status().json()
        assert (await admin.post(notes, json=data)).json() == resp
        assert (await admin.post(notes, json={**data, "message": "其他"})).status_code == 409
        event = library[1].get(ReviewEvent, resp["event_id"])
        assert str(event.version_id) == ids[1] and event.drawing == draw and event.time_ms == 150
        assert library[1].get(ReviewIssue, event.id).status == "待处理"
        feedback = (await admin.get(brief, headers=headers)).json()["feedback"]
        assert len(feedback) == 1 and feedback[0]["message"] == "内部补光" and feedback[0]["drawing"] == draw
        assert (await x.get(link(alpha))).json()["notes"] == []
        external = (await y.get(link(beta))).json()
        assert "内部补光" not in str(external) and len(external["notes"]) == 1
        assert "event_id" not in external["notes"][0]
        assert beta["token"] not in (await admin.get(project + "/shares")).text


async def test_revoke_and_expire_all_media(production, library, clients):
    admin, project, _, _ = production
    alpha, beta, ids = clients
    db = library[1]
    for invite, version in zip((alpha, beta), ids, strict=True):
        async with browser() as guest:
            detail = await enter(guest, invite)
            prefix = link(invite) + "/items/" + detail["items"][0]["id"] + "/"
            master = prefix + "master.m3u8"
            content = (await guest.get(master)).raise_for_status().text
            assert "/api/" not in content and "://" not in content
            variant = prefix + next(p for p in content.splitlines() if p.endswith(".m3u8"))
            playlist = (await guest.get(variant)).raise_for_status().text
            assert "/api/" not in playlist and "://" not in playlist and "#EXT-X-MAP" in playlist
            part = prefix + next(p for p in playlist.splitlines() if p.endswith(".mp4"))
            raw = "/api/v1/assets/" + str(db.get(MediaVersion, UUID(version)).asset_id)
            assert (await guest.get(raw)).status_code == 401
            paths = [master, variant, part, prefix + "poster", prefix + "preview.mp4"]
            for url in paths:
                response = await guest.get(url, headers={"Range": "bytes=1-20"})
                assert response.status_code == (200 if url.endswith("m3u8") else 206), url
                assert "no-store" in response.headers["cache-control"] and not response.is_redirect
            if invite == alpha:
                await post(admin, project + "/shares/" + invite["id"] + "/revoke", reason="结束")
            else:
                db.get(ExternalShare, UUID(invite["id"])).expires = datetime.now(UTC) - timedelta(seconds=1)
                db.commit()
            await denied(guest, invite, *paths)


async def test_signing_grant_is_live_and_removal_is_permanent(production, clients):
    admin, project, _, _ = production
    _, _, ids = clients
    async with member(admin, project, "制片") as (producer, uid), browser() as visitor:
        body = {"kind": "client", "versions": ids, "recipient": "丙", "title": "试片"}
        assert (await producer.post(project + "/shares", json=body)).status_code == 403
        url = project + "/members/" + uid
        (await admin.put(url, json={"role": "制片", "can_sign": True})).raise_for_status()
        invite = await publish(producer, project, **body)
        await enter(visitor, invite)
        for allow in (False, True):
            (await admin.put(url, json={"role": "制片", "can_sign": allow})).raise_for_status()
            await denied(visitor, invite)


async def test_pause_archive_and_cleanup_protection(production, clients, monkeypatch):
    admin, project, _, (a, _) = production
    alpha, beta, ids = clients
    route = project + "/shares"

    async def candidates():
        result = (await admin.get(project + "/media/usage")).raise_for_status().json()
        return {c["id"] for c in result["candidates"]}

    assert not set(ids) & await candidates()
    async with browser() as guest:
        await enter(guest, alpha)
        await enter(guest, beta)
        monkeypatch.setenv("STUDIO_EXTERNAL_SHARING", "0")
        assert not (await admin.get(route)).json()["enabled"]
        await denied(guest, alpha)
        await denied(guest, beta)
        assert (
            await admin.post(route, json={"kind": "client", "recipient": "甲", "title": "外审", "versions": ids})
        ).status_code == 403
        assert (
            await admin.post(route + "/" + alpha["id"] + "/reassign", json={"recipient": "乙", "reason": "变更"})
        ).status_code == 403
        await post(admin, route + "/" + alpha["id"] + "/revoke", reason="收回")
        monkeypatch.setenv("STUDIO_EXTERNAL_SHARING", "1")
        assert set(ids) & await candidates() == {ids[0]}
        await denied(guest, alpha)
        await enter(guest, beta)
        for revision, archived in ((5, True), (6, False)):
            (
                await admin.put(a.split("/shots/")[0] + "/archive", params={"revision": revision, "archived": archived})
            ).raise_for_status()
            await denied(guest, beta)


async def test_rework_resubmission_requires_separate_review(production, library):
    admin, project, _, (a, _) = production
    async with member(admin, project, "制片") as (producer, uid), browser() as vendor:
        original = (await upload(admin, a, 3)).raise_for_status().json()["version"]
        await post(
            admin, a + f"/versions/{original}/reviews?revision=4", action="退回返工", message="修正曝光", owner_id=uid
        )
        (job,) = (await tasks(admin, project)).values()
        invite = await publish(producer, project, kind="vendor", tasks=[{"id": job["id"], "revision": job["revision"]}])
        detail = await enter(vendor, invite)
        files = {"video": ("repair.mp4", (BUNDLE / "window.mp4").read_bytes())}
        endpoint = link(invite) + "/items/" + detail["items"][0]["id"] + "/deliver"
        submit = await vendor.post(endpoint, files=files, data={"note": "压暗高光", "request_id": str(uuid4())})
        assert submit.status_code == 201 and submit.json()["number"] == 2
        (job,) = (await tasks(admin, project)).values()
        assert job["status"] == "待验收" and job["version_id"] != original
        version = library[1].get(MediaVersion, UUID(job["version_id"]))
        assert version.review == "待复审" and str(version.replaces) == original
        reviews = a + f"/versions/{version.id}/reviews?revision=6"
        assert (await producer.post(reviews, json={"action": "通过"})).status_code == 403
        await post(admin, reviews, action="通过")


async def test_guest_oss_ranges_are_proxied_and_revocable(production, library, clients, monkeypatch):
    from io import BytesIO

    from app import guest_media
    from app.models import Asset

    admin, project, _, _ = production
    alpha, _, ids = clients
    db = library[1]
    v = db.get(MediaVersion, UUID(ids[0]))
    asset = db.get(Asset, UUID(v.renditions[0]["asset"]))
    payload = bytes(range(256)) * 4097
    asset.path = "oss://test/private/preview.mp4"
    asset.byte_size = len(payload)
    db.commit()
    requested = []

    def read(cfg, key, size, keep):
        assert size == len(payload) and keep
        requested.append(key)
        return BytesIO(payload)

    monkeypatch.setattr(guest_media, "cloud", lambda path: (None, path))
    monkeypatch.setattr(guest_media.storage, "ObjectReader", read)
    async with browser() as x:
        detail = await enter(x, alpha)
        url = link(alpha) + "/items/" + detail["items"][0]["id"] + "/level-0.mp4"
        for value, expected in [("123-", payload[123:]), ("4-8", payload[4:9]), ("-5", payload[-5:])]:
            r = await x.get(url, headers={"Range": "bytes=" + value})
            assert r.status_code == 206 and r.content == expected and "location" not in r.headers
            assert "oss://" not in str(r.headers) and "no-store" in r.headers["cache-control"]
        for bad in ("-", "-0", "7-5", "9999999-", "2-4,6-7"):
            r = await x.get(url, headers={"Range": "bytes=" + bad})
            assert r.status_code == 416 and r.headers["content-range"] == f"bytes */{len(payload)}"
        await post(admin, project + "/shares/" + alpha["id"] + "/revoke", reason="结束")
        await denied(x, alpha, url)
        assert len(requested) == 3


async def test_revoke_during_upload_leaves_no_delivery(production, library):
    admin, project, _, (a, _) = production
    uid = (await admin.get("/api/v1/session")).json()["user"]["id"]
    job = await post(admin, project + "/tasks", **plan(uid, a))
    invite = await publish(admin, project, kind="vendor", tasks=[{"id": job, "revision": 1}])
    async with browser() as vendor:
        detail = await enter(vendor, invite)
        endpoint = link(invite) + "/items/" + detail["items"][0]["id"] + "/deliver"
        req = vendor.build_request(
            "POST",
            endpoint,
            data={"request_id": str(uuid4())},
            files={"video": ("take.mp4", (BUNDLE / "train.mp4").read_bytes())},
        )
        body = req.read()

        async def interrupted():
            mid = len(body) // 2
            yield body[:mid]
            await post(admin, project + "/shares/" + invite["id"] + "/revoke", reason="停止交片")
            yield body[mid:]

        res = await vendor.post(endpoint, headers=req.headers, content=interrupted())
        assert res.status_code == 404
        assert (await tasks(admin, project))[job]["status"] == "待开始"
        assert library[1].scalar(select(MediaVersion.id).where(MediaVersion.shot_id == UUID(a.split("/")[-1]))) is None


async def test_vendor_reference_opt_in_and_expiry(production, library):
    admin, project, _, (a, _) = production
    uid = (await admin.get("/api/v1/session")).json()["user"]["id"]
    image = await catalog(admin, project, "片场")
    await release(admin, project, image, 0)
    ref = image["photos"][0]["id"]
    line = {"resource_id": image["id"], "owner_id": uid, "photo_id": ref}
    url = project + "/inputs/shots/" + a.split("/")[-1]
    (await admin.put(url, json={"mode": "必需", "shot_revision": 1, "items": [line]})).raise_for_status()
    job = await post(admin, project + "/tasks", **plan(uid, a))
    for download in [False, True]:
        invite = await publish(
            admin, project, kind="vendor", tasks=[{"id": job, "revision": 1, "refs": [ref]}], download=download
        )
        async with browser() as vendor:
            detail = await enter(vendor, invite)
            item = detail["items"][0]
            url = link(invite) + "/items/" + item["id"] + "/refs/" + item["refs"][0]["id"]
            assert (await vendor.get(url)).status_code == 200
            assert (await vendor.get(url + "?download=true")).status_code == (200 if download else 403)
            library[1].get(ExternalShare, UUID(invite["id"])).expires = datetime.now(UTC) - timedelta(seconds=1)
            library[1].commit()
            await denied(vendor, invite, url, url + "?download=true")
