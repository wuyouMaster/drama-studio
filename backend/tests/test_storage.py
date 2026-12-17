"""Use the real OSS SDK against a temporary, private HTTP origin."""

import base64
import hashlib
import json
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from urllib.parse import unquote, urlsplit

import alibabacloud_oss_v2 as oss
import av
import pytest
from PIL import Image
from test_library import AI, api_key

from app import storage

pytest_plugins = ["test_library"]


@pytest.fixture
def origin(monkeypatch):
    data = {}
    calls = []

    def etag(body):
        return '"' + hashlib.md5(body, usedforsecurity=False).hexdigest().upper() + '"'

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def serve(self):
            path = unquote(urlsplit(self.path).path)
            calls.append((self.command, path, self.headers))
            body = b""
            status = 200
            query = urlsplit(self.path).query
            if self.command == "POST" and "uploads" in query:
                body = (
                    b"<InitiateMultipartUploadResult><UploadId>test-upload</UploadId></InitiateMultipartUploadResult>"
                )
            elif "uploadId=test-upload" in query:
                if self.command == "GET":
                    part = ""
                    if path + ".part" in data:
                        blob = data[path + ".part"]
                        part = (
                            f"<Part><PartNumber>1</PartNumber><Size>{len(blob)}</Size><ETag>{etag(blob)}</ETag></Part>"
                        )
                    body = f"<ListPartsResult>{part}</ListPartsResult>".encode()
                elif self.command == "POST":
                    manifest = self.rfile.read(int(self.headers["Content-Length"]))
                    assert etag(data[path + ".part"]).strip('"').encode() in manifest
                    data[path] = data.pop(path + ".part")
                    body = b"<CompleteMultipartUploadResult><ETag>test</ETag></CompleteMultipartUploadResult>"
            elif self.command == "PUT":
                src = self.headers.get("x-oss-copy-source")
                if src:
                    assert self.headers["x-oss-copy-source-if-match"].strip('"') == etag(data[src]).strip('"')
                    data[path] = data[src]
                    body = b"<CopyObjectResult><ETag>test</ETag></CopyObjectResult>"
                else:
                    data[path] = self.rfile.read(int(self.headers["Content-Length"]))
            elif self.command == "DELETE":
                data.pop(path, None)
                status = 204
            elif path not in data:
                status = 404
            else:
                body = data[path]
                if bounds := self.headers.get("Range"):
                    start, end = map(int, bounds[6:].split("-"))
                    body = body[start : end + 1]
                    status = 206
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("x-oss-request-id", "local-tests")
            self.send_header("ETag", etag(data.get(path, b"")))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        do_POST = do_GET = do_HEAD = do_PUT = do_DELETE = serve

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        transport = oss.Client(
            oss.config.Config(
                region="cn-hangzhou",
                endpoint=f"http://127.0.0.1:{server.server_port}",
                disable_ssl=True,
                use_path_style=True,
                retry_max_attempts=1,
                credentials_provider=oss.credentials.StaticCredentialsProvider("example", "example"),
            )
        )
        signed = storage.client

        class Local:
            def __getattr__(self, key):
                return getattr(transport, key)

            def presign(self, *args, **kwargs):
                return signed(storage.settings()).presign(*args, **kwargs)

        monkeypatch.setattr(storage, "client", lambda cfg: Local())
        try:
            yield data, calls
        finally:
            server.shutdown()
            thread.join()


CONFIG = {
    "mode": "oss",
    "bucket": "demo-studio",
    "access_id": "example-id",
    "access_secret": "secret-oss-value",
    "domain": "media.example.org",
    "cdn_key": "example-cdn-key",
    "cdn": True,
}
URL = "/api/v1/storage"


def image():
    blob = BytesIO()
    Image.new("RGB", (48, 32), "teal").save(blob, "PNG")
    return blob.getvalue()


def stage(objects, grant, blob):
    fields = grant["fields"]
    assert grant["url"] == "https://demo-studio.oss-cn-hangzhou.aliyuncs.com"
    assert len(fields["x-oss-signature"]) == 64
    assert "secret-oss-value" not in str(grant)
    policy = json.loads(base64.b64decode(fields["policy"]))
    assert ["content-length-range", len(blob), len(blob)] in policy["conditions"]
    assert {"key": fields["key"]} in policy["conditions"]
    objects["/demo-studio/" + fields["key"]] = blob
    return grant["ticket"]


@pytest.mark.anyio
async def test_oss_storage(production, origin, tmp_path):
    http, project, other, shots = production
    objects, calls = origin
    assert (await http.get(URL)).json()["mode"] == "local"
    assert (await http.put(URL, json={**CONFIG, "domain": "http://bad"})).status_code == 422
    check = await http.post(URL + "/probe", json=CONFIG)
    assert check.is_success, check.text
    assert not objects
    result = await http.put(URL, json=CONFIG)
    assert result.is_success and not storage.config_file().stat().st_mode & 0o077
    assert "secret-oss-value" not in (await http.get(URL)).text
    pid = project.split("/")[-1]
    png = image()
    metadata = '{"name":"小夏","kind":"人物"}'
    body = {"project": pid, "files": [{"slot": "image", "name": "photo.png", "size": len(png)}]}
    grant = (await http.post(URL + "/uploads", json=body)).json()["uploads"][0]
    token = stage(objects, grant, png)
    data = {"metadata": metadata, "staged": json.dumps([token])}
    assert (await http.post(other + "/resources", data=data)).status_code == 422
    assert (
        await http.post(project + "/resources", data={**data, "staged": json.dumps([token + "x"])})
    ).status_code == 422
    saved = await http.post(project + "/resources", data=data)
    assert saved.status_code == 201, saved.text
    assert len(objects) == 2
    item = (await http.get(project + "/resources")).json()["items"][0]
    photo = f"/api/v1/resources/{item['id']}/photos/{item['cover']}"
    for thumb in ("", "?thumb=true"):
        res = await http.get(photo + thumb)
        assert res.status_code == 307
        url = urlsplit(res.headers["location"])
        assert url.hostname == "media.example.org"
        params, signature = url.query[9:].rsplit("-", 1)
        assert (
            signature == hashlib.md5(f"{url.path}-{params}-example-cdn-key".encode(), usedforsecurity=False).hexdigest()
        )
        assert objects["/demo-studio" + url.path].startswith(b"\xff\xd8" if thumb else b"\x89PNG")
    assert not list(tmp_path.rglob("*.png"))
    direct = await http.post(shots[0] + "/versions?revision=3&slot=S", files={"file": ("frame.png", png)})
    assert direct.is_success, direct.text
    assert len(objects) == 4
    assert (await http.put(URL, json={"mode": "local"})).is_success
    assert (await http.post(URL + "/uploads", json=body)).json() == {"uploads": []}
    link = (await http.get(photo)).headers["location"]
    assert "x-oss-signature=" in link and "x-oss-expires=" in link
    assert any(h.get("Range") for _, _, h in calls)


@pytest.mark.anyio
async def test_oss_camera_and_replay(production, origin):
    http, project, _, shots = production
    objects, _ = origin
    await http.put(URL, json=CONFIG)
    key = await api_key(http, project)
    clip = BytesIO()
    with av.open(clip, "w", format="mp4") as out:
        codec = out.add_stream("mpeg4", rate=24)
        codec.cctx.width = codec.cctx.height = 32
        out.mux(codec.encode(av.VideoFrame(32, 32, "yuv420p")))
        out.mux(codec.encode(None))
    wav = BytesIO()
    with wave.open(wav, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", ""))
        audio.writeframes(bytes(64000))
    files = [("S", "x.png", image()), ("video", "x.mp4", clip.getvalue()), ("audio", "x.wav", wav.getvalue())]
    plan = await http.post(
        AI + "/uploads", headers=key, json=[{"slot": k, "name": n, "size": len(b)} for k, n, b in files]
    )
    assert plan.is_success, plan.text
    tokens = [stage(objects, g, b) for g, (_, _, b) in zip(plan.json()["uploads"], files, strict=True)]
    data = {"staged": json.dumps(tokens)}
    assert (
        await http.post(shots[0] + "/versions?revision=3&slot=S", data={"staged": json.dumps(tokens[:1])})
    ).status_code == 422
    target = AI + "/shots/" + shots[0].split("/")[-1] + "/deliveries?revision=3"
    args = {"headers": {**key, "Idempotency-Key": "ai-oss"}, "data": data}
    result = await http.post(target, **args)
    assert result.is_success, result.text
    assert (await http.post(target, **args)).json() == result.json()
    versions = result.json()["versions"]
    assert len(versions) == 3 and versions[-1]["review"] == "待审核"
    assert (await http.get(versions[-1]["url"], headers=key)).status_code == 307
    original = set(objects)
    failed = await http.post(
        target[:-1] + "4",
        headers={**key, "Idempotency-Key": "fail"},
        files={"S": ("ok.png", image()), "video": ("bad.mp4", b"bad")},
    )
    assert failed.status_code == 422 and set(objects) == original


@pytest.mark.anyio
async def test_mcp_direct_and_no_bearer_at_cloud(tmp_path, monkeypatch):
    from uuid import uuid4

    import httpx

    from app import mcp_gateway

    key = uuid4()
    folder = tmp_path / str(key)
    folder.mkdir()
    (folder / "take.mp4").write_bytes(b"video-test")
    monkeypatch.setenv("STUDIO_MCP_ROOT", str(tmp_path))
    visited = []

    def local(request):
        assert request.headers["authorization"] == "Bearer mock-private"
        if request.url.path.endswith("uploads"):
            assert json.loads(request.content) == [{"slot": "video", "name": "take.mp4", "size": 10}]
            return httpx.Response(
                200,
                json={
                    "uploads": [{"url": "https://oss.example.org", "fields": {"key": "staging/x"}, "ticket": "ticket"}]
                },
            )
        if request.url.path.endswith("deliveries"):
            assert b"staged=" in request.content and b"video-test" not in request.content
            return httpx.Response(
                200,
                json={"request_id": "write", "action": "交付素材", "id": str(uuid4()), "code": "A01", "revision": 2},
            )
        if request.url.path.endswith("project"):
            return httpx.Response(
                200,
                json={"id": "demo", "key_id": str(key), "title": "样片", "scope": "deliver", "fps": 24, "episodes": []},
            )
        return httpx.Response(307, headers={"location": "https://cdn.example.org/take.mp4?auth_key=example"})

    def cloud(request):
        visited.append(request.url.host)
        assert "authorization" not in request.headers and "cookie" not in request.headers
        if request.method == "POST":
            assert b"video-test" in request.content
            return httpx.Response(204)
        return httpx.Response(200, content=b"downloaded", headers={"Content-Type": "video/mp4"})

    constructor = httpx.AsyncClient
    async with constructor(
        transport=httpx.MockTransport(local),
        base_url="https://studio.example.org/",
        headers={"Authorization": "Bearer mock-private"},
    ) as session:
        monkeypatch.setattr(
            mcp_gateway.httpx, "AsyncClient", lambda **opts: constructor(transport=httpx.MockTransport(cloud), **opts)
        )
        gateway = mcp_gateway.Gateway(session)
        await gateway.refresh()
        result = await gateway.write("deliveries", "write", uploads=[("video", "take.mp4")])
        assert result.revision == 2
        await gateway.download("file", False)
        assert next(folder.glob("studio-*.mp4")).read_bytes() == b"downloaded"
        assert visited == ["oss.example.org", "cdn.example.org"]


@pytest.mark.anyio
async def test_resume_binding_and_checks(production, library, tmp_path):
    from datetime import UTC, datetime, timedelta
    from uuid import UUID

    from app import transfers
    from app.models import Transfer

    http, project, other, _shots = production
    _, db = library
    partial = image() + bytes(transfers.CHUNK)
    first, last = partial[: transfers.CHUNK], partial[transfers.CHUNK :]
    spec = {
        "file": {"slot": "S", "name": "photo.png", "size": len(partial)},
        "md5": [hashlib.md5(b, usedforsecurity=False).hexdigest() for b in (first, last)],
    }
    key = await api_key(http, project)
    url = AI + "/transfers"
    assert (await http.post(url, headers=await api_key(http, project, "read"), json=spec)).status_code == 403
    assert (await http.post(url, headers=key, json={**spec, "project": other.split("/")[-1]})).status_code == 422
    plan = (await http.post(url, json=spec, headers=key)).json()
    assert [p["number"] for p in plan["missing"]] == [1, 2]
    root = url + "/" + plan["id"]
    assert (await http.post(root + "/complete", headers=key)).status_code == 409
    assert (await http.post(root + "/complete", headers=await api_key(http, project))).status_code == 404
    assert (await http.post(URL + "/transfers/" + plan["id"] + "/complete")).status_code == 404
    assert (
        await http.post(root + "/parts/2", headers=key, files={"file": ("part", b"x" * len(last))})
    ).status_code == 422
    for _ in range(2):
        assert (await http.post(root + "/parts/2", headers=key, files={"file": ("part", last)})).is_success
    resumed = (await http.post(url, json=spec, headers=key)).json()
    assert resumed["id"] == plan["id"] and [p["number"] for p in resumed["missing"]] == [1]
    assert (await http.post(root + "/parts/1", headers=key, files={"file": ("part", first)})).is_success
    for _ in range(2):
        assert (await http.post(root + "/complete", headers=key)).json() == {"ticket": "parts:" + plan["id"]}
    t = db.get(Transfer, UUID(plan["id"]))
    path = transfers.local(t)
    assert path.read_bytes() == partial
    t.expires = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    assert (await http.post(root + "/complete", headers=key)).status_code == 404
    transfers.expire(db)
    assert not path.exists()


@pytest.mark.anyio
async def test_oss_multipart_sign_resume_and_publish(production, origin):
    http, project, _, shots = production
    objects, _ = origin
    assert (await http.put(URL, json=CONFIG)).is_success
    payload = image()
    digest = hashlib.md5(payload, usedforsecurity=False)
    spec = {
        "project": project.split("/")[-1],
        "file": {"name": "start.png", "size": len(payload), "slot": "S"},
        "md5": [digest.hexdigest()],
    }
    url = URL + "/transfers"
    plan = (await http.post(url, json=spec)).json()
    grant = plan["missing"][0]
    assert grant["headers"]["Content-MD5"] == base64.b64encode(digest.digest()).decode()
    link = urlsplit(grant["url"])
    assert link.scheme == "https" and "uploadId=test-upload" in link.query and "partNumber=1" in link.query
    assert "secret-oss-value" not in str(plan)
    objects["/demo-studio" + link.path + ".part"] = payload
    again = (await http.post(url, json=spec)).json()
    assert again["id"] == plan["id"] and not again["missing"]
    ticket = (await http.post(url + "/" + plan["id"] + "/complete")).json()["ticket"]
    result = await http.post(shots[0] + "/versions?revision=3&slot=S", data={"staged": json.dumps([ticket])})
    assert result.status_code == 201, result.text
    assert sum("/media/" in name for name in objects) == 2
    media = project + "/media"
    candidates = (await http.get(media + "/usage")).json()["candidates"]
    assert len(candidates) == 1 and candidates[0]["temporary"]
    assert candidates[0]["bytes"] == len(payload)
    body = {"confirm": "清理所选素材", "selected": [{"id": plan["id"], "assets": [plan["id"]]}]}
    assert (await http.post(media + "/cleanup", json=body)).json() == {"removed": 1, "failed": 0}
    assert len(objects) == 2 and payload in objects.values()
    assert (await http.post(media + "/cleanup", json=body)).status_code == 409


def test_vertical_video_audio_and_cover(tmp_path):
    import subprocess

    from app.playback import get_ffmpeg_exe, render

    source = tmp_path / "take.mp4"
    subprocess.run(
        [
            get_ffmpeg_exe(),
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1080x1920:rate=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=450",
            "-t",
            "0.4",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            str(source),
        ],
        check=True,
    )
    before = source.read_bytes()
    cover, outputs = render(source, tmp_path)
    assert source.read_bytes() == before
    with Image.open(cover) as frame:
        assert frame.size == (540, 960) and frame.format == "JPEG"
    assert [meta["width"] for _, meta in outputs] == [360, 480, 720, 1080]
    for file, meta in outputs:
        with av.open(str(file)) as video:
            assert next(video.decode(video=0)).height == meta["height"]
            assert video.streams.video[0].codec_context.name == "h264"
            assert video.streams.audio[0].codec_context.name == "aac"


@pytest.mark.anyio
async def test_cloud_video_crash_recovery_retry_and_permissions(production, library, origin, monkeypatch):
    from uuid import UUID

    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app import playback
    from app.models import MediaVersion

    http, project, other, shots = production
    _, db = library
    objects, _ = origin
    await http.put(URL, json=CONFIG)
    clip = BytesIO()
    with av.open(clip, "w", format="mp4") as out:
        codec = out.add_stream("mpeg4", rate=24)
        codec.cctx.width = codec.cctx.height = 64
        out.mux(codec.encode(av.VideoFrame(64, 64, "yuv420p")))
        out.mux(codec.encode(None))
    result = await http.post(shots[0] + "/versions?revision=3&slot=video", files={"file": ("x.mp4", clip.getvalue())})
    uid = result.json()["version"]
    route = "/api/v1/versions/" + uid

    async def status():
        return (await http.get(route + "/playback")).json()

    assert (await status())["processing"] == "排队中"
    assert (await http.post(route + "/retry")).status_code == 409
    # Simulate restart after claim. Only allow this test's video on the transaction-bound worker.
    item = db.get(MediaVersion, UUID(uid))
    item.processing = "转码中"
    db.commit()
    monkeypatch.setattr(playback, "Session", lambda _: Session(db.get_bind(), join_transaction_mode="create_savepoint"))
    monkeypatch.setattr(playback, "select", lambda model: select(model).where(model.id == UUID(uid)))
    original = objects.copy()
    with monkeypatch.context() as patch:
        patch.setattr(playback, "get_ffmpeg_exe", lambda: "/missing/studio-ffmpeg")
        assert playback.process_one()
    assert (await status())["processing"] == "转码失败" and original == objects
    assert (await http.post(route + "/retry")).is_success
    assert playback.process_one()
    data = await status()
    assert data["processing"] == "已完成", data
    assert len(objects) == 3 and original.items() <= objects.items()
    for asset in [data["poster"], data["renditions"][0]["asset"]]:
        response = await http.get("/api/v1/assets/" + asset)
        assert response.status_code == 307
        assert urlsplit(response.headers["location"]).hostname == "media.example.org"
    assert not playback.process_one()
    master = route + "/hls/master.m3u8"
    result = await http.get(master)
    assert result.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    level = data["renditions"][0]["asset"]
    child = route + "/hls/" + level + ".m3u8"
    assert level + ".m3u8" in result.text
    assert "/api/v1/assets/" + level in (await http.get(child)).text
    assert (await http.get(route + "/hls/" + data["poster"] + ".m3u8")).status_code == 404
    media = project + "/media"
    assert (await http.post(other + "/media/jobs/" + uid, json={"action": "取消"})).status_code == 404
    usage = (await http.post(media + "/verify")).json()
    assert usage["stores"]["OSS"] == sum(map(len, objects.values()))
    body = {"confirm": "清理所选素材", "selected": [{"id": uid, "assets": [level]}]}
    assert (await http.post(media + "/cleanup", json={"selected": body["selected"]})).status_code == 422
    assert (await http.post(other + "/media/cleanup", json=body)).status_code == 409
    db.expire_all()
    item.active = True
    db.commit()
    assert not (await http.get(media + "/usage")).json()["candidates"]
    assert (await http.post(media + "/cleanup", json=body)).status_code == 409
    item.active = False
    db.commit()
    assert len(objects) == 3
    with monkeypatch.context() as patch:

        def offline(*args):
            raise OSError("offline")

        patch.setattr(storage, "remove", offline)
        assert (await http.post(media + "/cleanup", json=body)).json() == {"removed": 0, "failed": 1}
    assert (await http.get(master)).status_code == 404 and (await http.get(child)).status_code == 404
    assert (await http.post(media + "/cleanup", json=body)).status_code == 409
    body["selected"][0]["id"] = level
    assert (await http.post(media + "/cleanup", json=body)).json() == {"removed": 1, "failed": 0}
    assert len(objects) == 2 and original.items() <= objects.items()
    assert (await status())["processing"] == "已清理"
    assert (await http.post(media + "/jobs/" + uid, json={"action": "重新生成"})).is_success
    assert playback.process_one()
    assert len(objects) == 3 and (await status())["poster"] == data["poster"]
    http.cookies.clear()
    assert (await http.get(master)).status_code == 401
    assert (await http.get(route + "/playback")).status_code == 401
    assert (await http.post(route + "/retry")).status_code == 401


@pytest.mark.anyio
async def test_cancel_inflight_and_legacy_upgrade(production, library, monkeypatch):
    from uuid import UUID

    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app import playback
    from app.models import MediaVersion

    http, project, _, shots = production
    _, db = library
    clip = BytesIO()
    with av.open(clip, "w", format="mp4") as out:
        codec = out.add_stream("mpeg4", rate=24)
        codec.cctx.width = codec.cctx.height = 64
        out.mux(codec.encode(av.VideoFrame(64, 64, "yuv420p")))
        out.mux(codec.encode(None))
    result = await http.post(shots[0] + "/versions?revision=3&slot=video", files={"file": ("x.mp4", clip.getvalue())})
    uid = UUID(result.json()["version"])
    item = db.get(MediaVersion, uid)
    item.processing = "转码中"
    item.job = {"run": "interrupted", "attempts": 1}
    db.commit()
    monkeypatch.setattr(playback, "Session", lambda _: Session(db.get_bind(), join_transaction_mode="create_savepoint"))
    monkeypatch.setattr(playback, "select", lambda model: select(model).where(model.id == uid))
    url = project + f"/media/jobs/{uid}"
    assert (await http.post(url, json={"action": "取消"})).is_success
    with pytest.raises(playback.Cancelled):
        playback.checkpoint(uid, "interrupted", "保存播放文件", 85)
    assert not playback.process_one()
    assert (await http.post(url, json={"action": "重试"})).is_success
    assert playback.process_one()
    db.refresh(item)
    assert item.job["attempts"] == 2
    assert (await http.post(url, json={"action": "生成 HLS"})).status_code == 409
    old = item.renditions[0]["asset"]
    item.renditions = [{k: v for k, v in item.renditions[0].items() if k not in {"bandwidth", "average"}}]
    db.commit()
    assert (await http.post(url, json={"action": "生成 HLS"})).is_success
    assert (await http.get("/api/v1/assets/" + old)).is_success
    assert playback.process_one()
    db.refresh(item)
    assert item.renditions[0]["asset"] != old and item.renditions[0]["bandwidth"] > 0
    assert (await http.get("/api/v1/assets/" + old)).status_code == 404
    preview = (await http.get(project + "/media/usage")).json()
    assert any(c["id"] == old for c in preview["candidates"])
