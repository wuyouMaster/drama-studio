"""D03. Resume by actual ZIP identity and recover damaged local staging before publication."""

import errno
import hashlib
import json
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import alibabacloud_oss_v2 as oss
import pytest
from test_assignments import post, upload
from test_storage import CONFIG, URL, image

pytest_plugins = ["test_library", "test_storage"]
pytestmark = pytest.mark.anyio


async def test_full_and_delta_resume_by_representation(production):
    client, project, _, (a, b) = production
    base = project + "/releases"

    async def issue(**extra):
        spec = {"board": a.split("/")[-3], "audio": "optional", **extra}
        pre = (await client.post(base + "/preview", json=spec)).raise_for_status().json()
        return await post(client, base, **spec, reason="D03", request_id=str(uuid4()), token=pre["token"])

    for path, rev in ((a, 3), (b, 5)):
        vid = (await upload(client, path, rev)).raise_for_status().json()["version"]
        await post(client, f"{path}/versions/{vid}/reviews?revision={rev + 1}", action="通过并采用")
    first = await issue()
    second = await issue(base_id=first)
    url = f"{base}/{second}/package.zip"
    tags = set()
    for route in (url, url + "?delta=true"):
        full = (await client.get(route)).raise_for_status()
        tag = full.headers["etag"]
        assert tag == '"' + hashlib.sha256(full.content).hexdigest() + '"'
        tags.add(tag)
        for validator in (tag, full.headers["last-modified"]):
            partial = await client.get(route, headers={"Range": "bytes=17-", "If-Range": validator})
            assert partial.status_code == 206 and partial.content == full.content[17:]
        stale = await client.get(route, headers={"Range": "bytes=17-", "If-Range": '"stale"'})
        assert stale.status_code == 200 and stale.content == full.content
    assert len(tags) == 2


async def test_lost_and_corrupt_parts_are_repaired_before_publication(production, tmp_path):
    from app.demo_files import BUNDLE
    from app.transfers import CHUNK

    client, project, _, (shot, _) = production
    parts = [(BUNDLE / "train.webp").read_bytes().ljust(CHUNK, b"x"), b"tail"]
    plan = {
        "project": project.split("/")[-1],
        "file": {"slot": "S", "name": "frame.webp", "size": sum(map(len, parts))},
        "md5": [hashlib.md5(part, usedforsecurity=False).hexdigest() for part in parts],
    }
    url = "/api/v1/storage/transfers"
    start = (await client.post(url, json=plan)).raise_for_status().json()
    root = url + "/" + start["id"]
    staging = tmp_path / ".transfers" / start["id"]

    async def send(n):
        (await client.post(root + "/parts/" + str(n), files={"file": ("part", parts[n - 1])})).raise_for_status()

    async def resume(wanted):
        state = (await client.post(url, json=plan)).raise_for_status().json()
        assert state["id"] == start["id"]
        assert [p["number"] for p in state["missing"]] == wanted
        for n in wanted:
            await send(n)
        return (await client.post(root + "/complete")).raise_for_status().json()["ticket"]

    await send(1)
    staging.unlink()
    await resume([1, 2])
    with staging.open("r+b") as fd:
        fd.seek(CHUNK)
        fd.write(b"fail")
    ticket = await resume([2])
    commit = shot + "/versions?revision=3&slot=S"
    data = {"staged": json.dumps([ticket])}
    with staging.open("r+b") as fd:
        fd.seek(CHUNK - 8)
        fd.write(b"fail")
    assert (await client.post(commit, data=data)).status_code == 409
    assert await resume([1]) == ticket
    assert staging.read_bytes() == b"".join(parts)
    (await client.post(commit, data=data)).raise_for_status()


@pytest.mark.parametrize(("failure", "status"), [(errno.ENOSPC, 507), (errno.EIO, 503)])
async def test_failed_disk_flush_leaves_part_resumable(production, monkeypatch, failure, status):
    client, project, _, _ = production
    body = b"uncommitted"
    plan = {
        "project": project.split("/")[-1],
        "file": {"slot": "video", "name": "take.mp4", "size": len(body)},
        "md5": [hashlib.md5(body, usedforsecurity=False).hexdigest()],
    }
    url = "/api/v1/storage/transfers"
    start = (await client.post(url, json=plan)).raise_for_status().json()
    root = url + "/" + start["id"]

    def fail(_):
        raise OSError(failure, "injected")

    payload = {"file": ("part", body)}
    with monkeypatch.context() as patch:
        patch.setattr("app.transfers.os", SimpleNamespace(fsync=fail))
        assert (await client.post(root + "/parts/1", files=payload)).status_code == status
    assert (await client.post(root + "/complete")).status_code == 409
    resumed = (await client.post(url, json=plan)).raise_for_status().json()
    assert resumed["missing"] == start["missing"]
    (await client.post(root + "/parts/1", files=payload)).raise_for_status()
    (await client.post(root + "/complete")).raise_for_status()


async def test_oss_recover_completed_upload(production, origin, monkeypatch):
    # Real SDK over a private HTTP origin. Inject a transient service outage,
    # then a missing key, and finally corruption in a same-sized object.
    http, project, _, (shot, _) = production
    objects, calls = origin
    (await http.put(URL, json=CONFIG)).raise_for_status()
    blob = image()
    url = URL + "/transfers"
    spec = {
        "project": project.split("/")[-1],
        "file": {"name": "frame.png", "size": len(blob), "slot": "S"},
        "md5": [hashlib.md5(blob, usedforsecurity=False).hexdigest()],
    }

    async def start():
        return (await http.post(url, json=spec)).raise_for_status().json()

    async def finish(plan):
        key = "/demo-studio" + urlsplit(plan["missing"][0]["url"]).path
        objects[key + ".part"] = blob
        response = await http.post(url + "/" + plan["id"] + "/complete")
        ticket = response.raise_for_status().json()["ticket"]
        return key, {"staged": json.dumps([ticket])}

    def outage(*args, **kwargs):
        raise oss.exceptions.ServiceError(
            status_code=503,
            code="ServiceUnavailable",
            request_id="test",
            message="test",
            ec="",
            timestamp="",
            request_target="",
        )

    initial = await start()
    key, _ = await finish(initial)
    with monkeypatch.context() as patch:
        patch.setattr(oss.Client, "head_object", outage)
        assert (await http.post(url, json=spec)).status_code == 502
    resumed = await start()
    assert resumed["id"] == initial["id"] and resumed["missing"] == []
    calls.clear()
    assert (await start())["id"] == initial["id"]
    assert [method for method, path, _ in calls if path == key] == ["HEAD"]

    del objects[key]
    replacement = await start()
    assert replacement["id"] != initial["id"]
    key, body = await finish(replacement)
    # A valid PNG with a damaged trailing byte can still be decoded by Pillow.
    objects[key] = blob[:-1] + bytes([blob[-1] ^ 1])
    commit = shot + "/versions?revision=3&slot=S"
    assert (await http.post(commit, data=body)).status_code == 409
    assert not any("/media/" in path for path in objects)
    fresh = await start()
    assert fresh["id"] != replacement["id"]
    _, body = await finish(fresh)
    assert (await http.post(commit, data=body)).status_code == 201
    assert sum("/media/" in path for path in objects) == 2


async def test_oss_merged_before_disconnect_rechecks_last_part(production, origin, monkeypatch):
    from app.transfers import CHUNK

    http, project, _, (shot, _) = production
    objects, calls = origin
    (await http.put(URL, json=CONFIG)).raise_for_status()
    parts = [image().ljust(CHUNK, b"x"), b"tail"]
    url = URL + "/transfers"
    spec = {
        "project": project.split("/")[-1],
        "file": {"name": "frame.png", "size": sum(map(len, parts)), "slot": "S"},
        "md5": [hashlib.md5(part, usedforsecurity=False).hexdigest() for part in parts],
    }
    plan = (await http.post(url, json=spec)).raise_for_status().json()
    key = "/demo-studio" + urlsplit(plan["missing"][0]["url"]).path
    objects[key] = b"".join(parts)

    def merged(*args, **kwargs):
        error = oss.exceptions.ServiceError(
            status_code=404,
            code="NoSuchUpload",
            request_id="test",
            message="test",
            ec="",
            timestamp="",
            request_target="",
        )
        raise oss.exceptions.OperationError(name="ListParts", error=error)

    # OSS completed the upload, but the application never recorded the result.
    with monkeypatch.context() as patch:
        patch.setattr(oss.Client, "list_parts", merged)
        resumed = (await http.post(url, json=spec)).raise_for_status().json()
    assert resumed["id"] == plan["id"] and not resumed["missing"]
    ranges = [headers["Range"] for method, path, headers in calls if method == "GET" and path == key]
    assert ranges == [f"bytes=0-{CHUNK - 1}", f"bytes={CHUNK}-{CHUNK + 3}"]
    complete = (await http.post(url + "/" + plan["id"] + "/complete")).raise_for_status().json()
    objects[key] = parts[0] + b"fail"
    data = {"staged": json.dumps([complete["ticket"]])}
    assert (await http.post(shot + "/versions?revision=3&slot=S", data=data)).status_code == 409
    assert not any("/media/" in path for path in objects)


@pytest.mark.parametrize("automated", [False, True])
async def test_lost_commit_ack_retains_delivered_original(production, monkeypatch, automated):
    from sqlalchemy.orm import Session
    from test_library import AI, api_key

    from app.demo_files import BUNDLE

    client, project, _, (shot, _) = production
    raw = (BUNDLE / "train.mp4").read_bytes()
    sid = shot.split("/")[-1]
    headers = {**await api_key(client, project), "Idempotency-Key": "ack-loss"} if automated else {}

    async def send():
        if automated:
            return await client.post(
                f"{AI}/shots/{sid}/deliveries?revision=3", headers=headers, files={"video": ("train.mp4", raw)}
            )
        return await upload(client, shot, 3)

    original = Session.commit

    def drop_reply(db):
        original(db)
        raise ConnectionError("commit response lost")

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", drop_reply)
        with pytest.raises(ConnectionError, match="commit response lost"):
            await send()
    retried = await send()
    assert retried.status_code == (200 if automated else 409)
    if automated:
        assert (
            retried.json() == (await client.get(AI + "/receipts/ack-loss", headers=headers)).raise_for_status().json()
        )
    review = (await client.get(project + "/reviews")).raise_for_status().json()
    videos = next(row["videos"] for row in review["shots"] if row["id"] == sid)
    assert len(videos) == 1
    assert (await client.get("/api/v1/assets/" + videos[0]["asset"])).raise_for_status().content == raw
