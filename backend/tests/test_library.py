import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import engine, session
from app.import_v10 import PROFILE, import_board
from app.library import resolve_asset
from app.main import app
from app.models import Asset, Shot


def test_reject_escape(tmp_path):
    folder = tmp_path / "assets"
    folder.mkdir()
    hidden = tmp_path / "private"
    hidden.write_text("hidden")
    (folder / "link").symlink_to(hidden)
    for unsafe in ["../private", "link", "missing"]:
        with pytest.raises(FileNotFoundError):
            resolve_asset(folder, unsafe)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def library(tmp_path, monkeypatch):
    from collections import deque

    # Isolate each simulated studio's sign-in budget. Keep the production threshold.
    monkeypatch.setattr("app.access._attempts", deque())
    monkeypatch.setenv("STUDIO_STORAGE_CONFIG", str(tmp_path / "storage.json"))
    for variable in ("OSS_ACCESS_KEY_ID", "OSS_ACCESS_KEY_SECRET", "STUDIO_CDN_KEY"):
        monkeypatch.delenv(variable, raising=False)
    # Isolate test rows inside a transaction that never commits.
    with engine().connect() as connection:
        transaction = connection.begin()

        def request_session():
            with Session(connection, join_transaction_mode="create_savepoint") as db:
                yield db

        with Session(connection, join_transaction_mode="create_savepoint") as db:
            app.dependency_overrides[session] = request_session
            try:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
                    from datetime import UTC, datetime, timedelta

                    from app.access import digest
                    from app.models import Account, Login

                    user = Account(
                        username="test-" + uuid4().hex, name="制片测试", admin=True, temporary=False, secret="unused"
                    )
                    db.add(user)
                    db.flush()
                    token = uuid4().hex
                    db.add(
                        Login(
                            digest=digest(token), account_id=user.id, expires=datetime.now(UTC) + timedelta(minutes=5)
                        )
                    )
                    db.commit()
                    http.cookies.set("studio_session", token)
                    yield http, db
            finally:
                app.dependency_overrides.clear()
        transaction.rollback()


@pytest.mark.anyio
async def test_unknown_ids(library):
    http, _ = library
    assert (await http.get(f"/api/v1/assets/{uuid4()}")).status_code == 404
    assert (await http.get("/api/v1/assets/bad-id")).status_code == 422
    assert (await http.get(f"/api/v1/boards/{uuid4()}")).status_code == 404


@pytest.mark.skipif("V10_ROOT" not in os.environ, reason="requires the V10 source delivery")
@pytest.mark.anyio
async def test_import_and_serve(library):
    http, db = library
    key = f"test-{uuid4()}"
    root = Path(os.environ["V10_ROOT"])
    source = json.loads((root / "制作/锁定数据.json").read_text(encoding="utf-8"))
    counts = import_board(db, root, key)
    assert counts[:2] == (len(source["scenes"]), len(source["rows"]))
    assert import_board(db, root, key) == counts
    board = (await http.get("/api/v1/boards/" + key)).json()
    assert "root" not in board
    assert len(board["scenes"]) == counts[0]
    assert len(board["rows"]) == counts[1]
    assert len(set(db.scalars(select(Shot.id).where(Shot.board_id == key)))) == counts[1]
    shots = {r["镜号"]: r for r in board["rows"]}
    for reused, original in PROFILE.get("reused", {}).items():
        assert shots[reused]["frames"] == shots[original]["frames"]
    ids = {doc["asset"] for doc in board["documents"]}
    for row in shots.values():
        if row["工作流"]:
            ids.add(row["工作流"])
        for frame in (row["frames"] or {}).values():
            ids.update(frame.values())
    assert len(ids) == counts[2]
    for asset in db.scalars(select(Asset).where(Asset.board_id == key)):
        assert str(asset.id) in ids
        response = await http.get(f"/api/v1/assets/{asset.id}")
        assert response.status_code == 200
        assert response.content == (root / asset.path).read_bytes()


@pytest.mark.anyio
async def test_edit_timing_and_media(library, tmp_path, monkeypatch):
    import wave
    from io import BytesIO

    import av
    from PIL import Image

    monkeypatch.setenv("MEDIA_DIR", str(tmp_path))
    http, _db = library

    async def post(url, data):
        r = await http.post("/api/v1/" + url, json=data)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    project = await post("projects", {"title": "测试片场"})
    ep = await post("projects/" + project + "/episodes", {"title": "风雨", "number": 1})
    route = f"episodes/{ep}/shots"
    draft = {"镜号": "01", "场": "A", "场次": {"title": "街口"}, "动作": "走近", "净帧": 48}
    await post(route + "?revision=1", draft)
    assert (await http.post("/api/v1/" + route + "?revision=1", json=draft)).status_code == 409

    async def load():
        return (await http.get("/api/v1/boards/" + ep)).json()

    draft.pop("场次")
    await post(route + "?revision=2", {**draft, "镜号": "02"})
    uid = (await load())["rows"][0]["id"]
    path = f"/api/v1/{route}/{uid}"
    assert (await http.put(path + "?revision=3", json={**draft, "净帧": 85})).status_code == 200
    assert (await load())["rows"][1]["全片入"] == "00:00:03:13"

    async def upload(slot, name, body, code=201):
        rev = (await load())["revision"]
        resp = await http.post(f"{path}/versions?revision={rev}&slot={slot}", files={"file": (name, body)})
        assert resp.status_code == code, resp.text
        return resp.json()

    await upload("S", "fake.jpg", b"not a photo", 422)
    assert (await load())["revision"] == 4
    img = BytesIO()
    Image.new("RGB", (24, 24)).save(img, "PNG")
    await upload("S", "first.png", img.getvalue())
    assert (await load())["rows"][0]["首尾图"] == "待补齐"
    await upload("E", "last.png", img.getvalue())
    sound = BytesIO()
    with wave.open(sound, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(bytes(32000))
    await upload("audio", "声轨.wav", sound.getvalue())
    video = BytesIO()
    with av.open(video, "w", format="mp4") as container:
        codec = container.add_stream("mpeg4", rate=24)
        codec.cctx.width = codec.cctx.height = 32
        container.mux(codec.encode(av.VideoFrame(32, 32, "yuv420p")))
        container.mux(codec.encode(None))
    await upload("video", "镜头.mp4", video.getvalue())
    result = (await load())["rows"][0]
    assert result["首尾图"] == "已选双帧"
    assert len(result["versions"]) == 4
    film = next(v for v in result["versions"] if v["slot"] == "video")
    data = await http.get("/api/v1/assets/" + film["asset"], headers={"Range": "bytes=0-99"})
    assert data.status_code == 206
    assert data.content == video.getvalue()[:100]
    assert (await http.put(f"/api/v1/projects/{project}/archive?revision=1&archived=true")).status_code == 200
    assert (await http.put(path + "?revision=8", json=draft)).status_code == 409


@pytest.fixture
async def production(library, tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path))
    client, _ = library

    async def create(url, **data):
        result = await client.post("/api/v1/" + url, json=data)
        assert result.status_code == 201, result.text
        return result.json()["id"]

    project = await create("projects", title="拍摄")
    other = await create("projects", title="另一部剧")
    episode = await create(f"projects/{project}/episodes", title="归来", number=1)
    shots = f"episodes/{episode}/shots"
    await create(shots + "?revision=1", 镜号="A", 场="S", 场次={"title": "门前"}, 动作="敲门", 净帧=48)
    await create(shots + "?revision=2", 镜号="B", 场="S", 动作="进门", 净帧=24)
    rows = (await client.get(f"/api/v1/boards/{episode}")).json()["rows"]
    return (
        client,
        f"/api/v1/projects/{project}",
        f"/api/v1/projects/{other}",
        [f"/api/v1/{shots}/{row['id']}" for row in rows],
    )


@pytest.mark.anyio
async def test_catalog_and_link_boundaries(production):
    import json
    from io import BytesIO

    from PIL import Image

    http, project, other, shots = production
    url = project + "/resources"
    data = {"metadata": json.dumps({"name": "阿七", "code": "p01", "kind": "人物"})}
    png = BytesIO()
    Image.new("RGB", (48, 32), "teal").save(png, "PNG")
    images = {"image": ("定妆.png", png.getvalue())}
    resource = (await http.post(url, data=data, files=images)).json()["id"]
    foreign = (await http.post(other + "/resources", data=data)).json()["id"]
    assert (await http.post(url, data=data)).status_code == 409
    route = url + "/" + resource

    async def get_item():
        return (await http.get(url)).json()["items"][0]

    first = (await get_item())["cover"]
    photo = f"/api/v1/resources/{resource}/photos/{first}"
    assert (await http.get(photo)).content == png.getvalue()
    assert (await http.get(photo + "?thumb=1")).headers["content-type"] == "image/jpeg"
    assert (await http.put(route + "?revision=1", data=data, files=images)).is_success
    assert (await get_item())["cover"] != first
    assert (await http.put(route + f"/cover/{first}?revision=1")).status_code == 409
    assert (await http.put(route + f"/cover/{first}?revision=2")).is_success
    assert (await get_item())["cover"] == first

    async def link(index, rev, ids):
        return await http.put(shots[index] + f"/resources?revision={rev}", json={"ids": ids})

    assert (await link(0, 3, [resource, foreign])).status_code == 409
    assert not (await get_item())["uses"]
    assert (await link(0, 3, [resource])).is_success
    assert (await http.put(route + "/archive?revision=3&archived=true")).is_success
    assert (await link(1, 4, [resource])).status_code == 409
    assert (await get_item())["uses"][0]["code"] == "A"
    assert (await link(0, 4, [])).is_success
    assert not (await get_item())["uses"]
    assert (await http.put(route + "/archive?revision=4&archived=false")).is_success
    assert (await link(1, 5, [resource])).is_success


@pytest.mark.anyio
async def test_video_decisions_and_revisions(production):
    from io import BytesIO

    import av

    http, project, _, shots = production
    clip = BytesIO()
    with av.open(clip, "w", format="mp4") as out:
        codec = out.add_stream("mpeg4", rate=24)
        codec.cctx.width = codec.cctx.height = 32
        out.mux(codec.encode(av.VideoFrame(32, 32, "yuv420p")))
        out.mux(codec.encode(None))

    async def upload(rev, old="", note="", shot=0):
        return await http.post(
            shots[shot] + f"/versions?revision={rev}&slot=video" + ("&replaces=" + old if old else ""),
            files={"file": ("take.mp4", clip.getvalue())},
            data={"note": note},
        )

    async def review(version, rev, action, message="", **fields):
        return await http.post(
            shots[0] + f"/versions/{version}/reviews?revision={rev}",
            json=dict(action=action, message=message, **fields),
        )

    async def versions():
        return (await http.get(project + "/reviews")).json()["shots"][0]["videos"]

    v1 = (await upload(3)).json()["version"]
    assert (await versions())[0]["active"] is False
    adopt = shots[0] + f"/versions/{v1}?revision=4&active=true"
    assert (await http.put(adopt)).status_code == 409
    assert (await review(v1, 4, "退回返工", " ")).status_code == 422
    assert (await review(v1, 4, "开始返工")).status_code == 409
    assert (await review(v1, 4, "通过并采用")).is_success
    assert (await versions())[0]["active"]
    assert (await review(v1, 4, "退回返工", "过期")).status_code == 409
    assert (await review(v1, 5, "退回返工", "口型错位", category="口型", time_ms=10)).is_success
    assert not (await versions())[0]["active"]
    assert (await review(v1, 6, "撤回返工", "重新核对")).is_success
    assert (await versions())[0]["review"] == "待审核"
    assert (await review(v1, 7, "退回返工", "画面抖动", owner="小林")).is_success
    assert (await review(v1, 8, "通过")).status_code == 409
    assert (await review(v1, 8, "更新返工", owner="小张", priority="紧急")).is_success
    assert (await upload(9, v1)).status_code == 422
    assert (await upload(9, v1, "其他镜", shot=1)).status_code == 409
    v2 = (await upload(9, v1, "已稳定")).json()["version"]
    assert (await upload(10, v1, "重交两次")).status_code == 409
    assert (await review(v1, 10, "通过并采用")).status_code == 409
    assert (await review(v2, 10, "通过并采用")).is_success
    v3 = (await upload(11)).json()["version"]
    assert (await review(v3, 12, "通过并采用")).is_success
    new, second, first = await versions()
    assert new["active"] and not second["active"] and not first["active"]
    assert second["replaces"] == v1
    assert first["review"] == "已重交" and first["events"][0]["action"] == "重交新版"
    assert first["events"][-2]["time_ms"] == 10


@pytest.mark.anyio
async def test_membership_account_and_task_boundaries(production):
    http, project, other, shots = production
    user = "actor-" + uuid4().hex
    password = uuid4().hex
    result = await http.post("/api/v1/accounts", json={"name": "制作成员", "username": user, "password": password})
    assert result.status_code == 201
    uid = result.json()["id"]
    tasks = project + "/tasks"
    member = project + "/members/" + uid
    assert (await http.put(member, json={"role": "制作"})).is_success
    assert (
        await http.post(other + "/tasks", json={"owner_id": uid, "stage": "分镜", "title": "隔离"})
    ).status_code == 422
    assert (
        await http.post(
            tasks, json={"owner_id": uid, "stage": "分镜", "title": "错集", "shot_id": shots[0].split("/")[-1]}
        )
    ).status_code == 422
    tid = (await http.post(tasks, json={"owner_id": uid, "stage": "分镜", "title": "分镜确认"})).json()["id"]
    route = tasks + "/" + tid + "/actions?revision="
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get(tasks)).status_code == 401
        assert (await client.post("/api/v1/login", json={"username": user, "password": password})).is_success
        assert (await client.get(tasks)).status_code == 401
        assert (await client.post("/api/v1/password", json={"previous": password, "password": uuid4().hex})).is_success
        assert (await client.get("/api/v1/accounts")).status_code == 403
        assert (await client.get(other + "/resources")).status_code == 403
        assert (await client.get(other + "/reviews")).status_code == 403
        assert (await client.put(member, json={"role": "制片"})).status_code == 403
        assert (await client.post(route + "1", json={"action": "开始制作"})).is_success
        assert (await client.post(route + "1", json={"action": "提交验收"})).status_code == 409
        assert (await client.post(route + "2", json={"action": "提交验收"})).is_success
        assert (await client.post(route + "3", json={"action": "验收通过"})).status_code == 403
        assert (await http.post(route + "3", json={"action": "退回修改"})).status_code == 422
        assert (await http.post(route + "3", json={"action": "退回修改", "message": "待核图"})).is_success
        inbox = (await client.get("/api/v1/notices")).json()
        assert inbox[0]["url"].endswith(tid)
        assert (await http.put("/api/v1/notices?notice=" + str(inbox[0]["id"]))).is_success
        assert not (await client.get("/api/v1/notices")).json()[0]["seen"]
        assert (await client.put("/api/v1/notices", headers={"Origin": "http://untrusted.test"})).status_code == 403
        assert (await client.get("/api/v1/storage")).status_code == 403
        assert (await client.put("/api/v1/storage", json={"mode": "local"})).status_code == 403
        maker_key = await api_key(client, project)
        assert (await client.get(AI + "/project", headers=maker_key)).is_success
        assert (await http.put(member, json={"role": "只读"})).is_success
        assert (await client.get(AI + "/project", headers=maker_key)).status_code == 401
        assert (await client.post(project + "/api-keys", json={"name": "测试"})).status_code == 403
        asset = project + "/resources"
        assert (await client.post(asset, data={"metadata": '{"kind":"人物","name":"客人"}'})).status_code == 403
        assert (
            await client.post(asset + "/batch", data={"metadata": "[]"}, files={"image": ("x.jpg", b"invalid")})
        ).status_code == 403
        assert (
            await client.put(asset + f"/{uuid4()}/shots?revision=1", json={"add": [], "remove": [], "revisions": {}})
        ).status_code == 403
        assert (await client.post(route + "4", json={"action": "提交验收"})).status_code == 403
        assert (await http.put(member, json={"role": None})).is_success
        assert (await client.get(tasks)).status_code == 403
        assert (await client.get("/api/v1/notices")).json() == []
        assert (await http.put("/api/v1/accounts/" + uid, json={"password": uuid4().hex})).is_success
        assert (await client.get("/api/v1/projects")).status_code == 401


@pytest.mark.anyio
async def test_maker_reviewer_rework_flow(production, tmp_path, monkeypatch):
    import hashlib
    from io import BytesIO

    import av
    from PIL import Image

    http, project, _, shots = production

    async def signin(client, role):
        credentials = {"username": "role" + uuid4().hex, "password": uuid4().hex}
        uid = (await http.post("/api/v1/accounts", json={**credentials, "name": role})).json()["id"]
        assert (await http.put(project + "/members/" + uid, json={"role": role})).is_success
        assert (await client.post("/api/v1/login", json=credentials)).is_success
        assert (
            await client.post("/api/v1/password", json={"previous": credentials["password"], "password": uuid4().hex})
        ).is_success
        return uid

    async def decision(client, vid, revision, action, **args):
        return await client.post(
            f"{shots[0]}/versions/{vid}/reviews?revision={revision}", json={"action": action, **args}
        )

    def client():
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

    async with client() as maker, client() as checker, client() as other:
        uid = await signin(maker, "制作")
        await signin(checker, "审核")
        await signin(other, "制作")
        monkeypatch.setenv("MEDIA_DIR", str(tmp_path))
        clip = BytesIO()
        with av.open(clip, "w", format="mp4") as out:
            codec = out.add_stream("mpeg4", rate=24)
            codec.cctx.width = codec.cctx.height = 32
            out.mux(codec.encode(av.VideoFrame(32, 32, "yuv420p")))
            out.mux(codec.encode(None))
        file = {"file": ("demo.mp4", clip.getvalue())}
        url = shots[0] + "/versions?slot=video&revision="
        assert (await checker.post(url + "3", files=file)).status_code == 403
        transfer = "/api/v1/storage/transfers"
        spec = {
            "project": project.split("/")[-1],
            "file": {"slot": "video", "name": "demo.mp4", "size": len(clip.getvalue())},
            "md5": [hashlib.md5(clip.getvalue(), usedforsecurity=False).hexdigest()],
        }
        assert (await checker.post(transfer, json=spec)).status_code == 403
        task = (await maker.post(transfer, json=spec)).json()
        assert (await other.post(transfer, json=spec)).json()["id"] != task["id"]
        path = transfer + "/" + task["id"]
        assert (await other.post(path + "/parts/1", files=file)).status_code == 404
        assert (await maker.post(path + "/parts/1", files=file)).is_success
        assert (await other.post(path + "/complete")).status_code == 404
        assert (await maker.post(path + "/complete")).is_success
        vid = (await maker.post(url + "3", files=file)).json()["version"]
        playback = "/api/v1/versions/" + vid
        media = project + "/media"
        job = media + "/jobs/" + vid
        assert (await checker.get(media + "/jobs")).json()[0]["id"] == vid
        assert (await checker.post(job, json={"action": "取消"})).status_code == 403
        assert (await maker.post(media + "/verify")).status_code == 403
        assert (
            await maker.post(
                media + "/cleanup", json={"confirm": "清理所选素材", "selected": [{"id": vid, "assets": [vid]}]}
            )
        ).status_code == 403
        for name in ["优先", "恢复顺序", "取消", "重试"]:
            assert (await maker.post(job, json={"action": name})).is_success
        assert (await maker.post(job, json={"action": "重新生成"})).status_code == 409
        assert not (await checker.get(playback + "/playback")).json()["can_retry"]
        assert (await checker.post(playback + "/retry")).status_code == 403
        assert (await decision(maker, vid, 4, "通过并采用")).status_code == 403
        assert (await decision(checker, vid, 4, "退回返工", owner_id=uid, message="返工", reviewer="冒用")).is_success
        queue = (await maker.get(project + "/reviews")).json()["shots"][0]
        assert queue["videos"][0]["events"][0]["reviewer"].startswith("审核 · ")
        assert (await decision(other, vid, 5, "开始返工")).status_code == 403
        assert (await decision(maker, vid, 5, "开始返工")).is_success
        task = (await maker.get(project + "/tasks")).json()["tasks"][0]
        assert task["status"] == "进行中" and task["owner_id"] == uid
        assert (
            await http.post(
                f"{project}/tasks/{task['id']}/actions?revision={task['revision']}", json={"action": "提交验收"}
            )
        ).status_code == 409
        resubmit = url + "6&replaces=" + vid
        assert (await other.post(resubmit, files=file, data={"note": "不可替交"})).status_code == 403
        next_id = (await maker.post(resubmit, files=file, data={"note": "修正"})).json()["version"]
        assert (await checker.get(project + "/tasks")).json()["tasks"][0]["status"] == "待验收"
        assert (await decision(checker, next_id, 7, "通过并采用")).status_code == 403
        assert (await decision(checker, next_id, 7, "通过")).is_success
        assert (await maker.get(project + "/tasks")).json()["tasks"][0]["status"] == "已完成"
        assert "通过" in (await maker.get("/api/v1/notices")).json()[0]["body"]
        png = BytesIO()
        Image.new("RGB", (16, 16)).save(png, "PNG")
        await maker.post(
            project + "/resources",
            data={"metadata": '{"code":"P1","kind":"人物","name":"甲"}'},
            files={"image": ("a.png", png.getvalue())},
        )
        resource = (await maker.get(project + "/resources")).json()["items"][0]
        assert (await http.put(project + "/members/" + uid, json={"role": None})).is_success
        for link in (
            "/assets/" + queue["videos"][0]["asset"],
            "/boards/" + queue["board"],
            f"/resources/{resource['id']}/photos/{resource['cover']}",
        ):
            assert (await maker.get("/api/v1" + link)).status_code == 403


@pytest.mark.anyio
async def test_direct_upload_rolls_back_all_files(library, tmp_path, monkeypatch):
    import json
    import wave
    from io import BytesIO

    from PIL import Image

    monkeypatch.setenv("MEDIA_DIR", str(tmp_path))
    http, _ = library
    result = await http.post("/api/v1/projects", json={"title": "从空白开始", "first_episode": "初见"})
    assert result.status_code == 201
    ep = result.json()["episode"]
    url = f"/api/v1/episodes/{ep}/uploads?revision=1"
    board_url = f"/api/v1/boards/{ep}"
    shot = {"镜号": "S01", "场": "S", "场次": {"title": "街角"}, "动作": "", "净帧": 24}
    meta = {"metadata": json.dumps({"shot": shot, "note": "手动上传"})}
    image = BytesIO()
    Image.new("RGB", (12, 12)).save(image, "PNG")
    frame = ("首图.png", image.getvalue())
    wav = BytesIO()
    with wave.open(wav, "wb") as sound:
        sound.setparams((1, 2, 16000, 0, "NONE", ""))
        sound.writeframes(bytes(32000))
    files = {"S": frame, "audio": ("声音.wav", wav.getvalue()), "video": ("坏片.mp4", b"invalid media")}
    assert (await http.post(url, data=meta, files=files)).status_code == 422
    board = (await http.get(board_url)).json()
    assert board["revision"] == 1 and not board["rows"] and not board["allScenes"]
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]
    del files["video"]
    saved = await http.post(url, data=meta, files=files)
    assert saved.status_code == 201, saved.text
    assert saved.json()["revision"] == 2
    assert (await http.post(url, data=meta, files=files)).status_code == 409
    update = {"metadata": json.dumps({"uid": saved.json()["id"]})}
    assert (await http.post(url[:-1] + "2", data=update, files={"E": frame})).status_code == 201
    rows = (await http.get(board_url)).json()["rows"]
    assert len(rows) == 1 and len(rows[0]["versions"]) == 3
    assert rows[0]["首尾图"] == "已选双帧"


@pytest.mark.anyio
async def test_reference_batches_and_reverse_links(production, tmp_path):
    import json
    from io import BytesIO

    from PIL import Image

    http, project, other, paths = production
    url = project + "/resources"
    actor = {"kind": "人物", "name": "林姑娘"}
    photo = BytesIO()
    Image.new("RGB", (30, 32), "blue").save(photo, "PNG")
    files = [("image", (x + ".png", photo.getvalue())) for x in ("正面", "背面")]
    bad = [files[0], ("image", ("坏图.png", b"invalid"))]
    data = {"metadata": json.dumps(actor)}

    async def catalog():
        return (await http.get(url)).json()["items"]

    assert (await http.post(url, data=data, files=bad)).status_code == 422
    assert not await catalog()
    assert not [path for path in tmp_path.rglob("*") if path.is_file()]
    batch = {
        "metadata": json.dumps([{"kind": "道具", "name": "灯笼"}, {"kind": "道具", "name": "纸扇", "code": "D01"}])
    }
    assert (await http.post(url + "/batch", data=batch, files=bad)).status_code == 422
    assert not await catalog()
    assert not [path for path in tmp_path.rglob("*") if path.is_file()]
    result = await http.post(url + "/batch", data=batch, files=files)
    assert result.status_code == 201, result.text
    props = await catalog()
    assert [(p["name"], p["code"]) for p in props] == [("纸扇", "D01"), ("灯笼", "D02")]
    assert (await http.post(url + "/batch", data=batch, files=files)).status_code == 409
    assert len(await catalog()) == 2
    result = await http.post(url, data=data, files=files)
    assert result.status_code == 201, result.text
    rid = result.json()["id"]
    item = url + "/" + rid
    resource = (await catalog())[-1]
    assert resource["code"] == "P01" and len(resource["photos"]) == 2
    data["metadata"] = json.dumps({**actor, "code": "P01"})
    data["keep_cover"] = "true"
    assert (await http.put(item + "?revision=1", data=data, files=files)).is_success
    changed = (await catalog())[-1]
    assert changed["cover"] == resource["cover"] and len(changed["photos"]) == 4
    assert (await http.put(item + "?revision=2", data=data, files=bad)).status_code == 422
    assert (await catalog())[-1] == changed
    assert (await http.post(url, data={"metadata": json.dumps({"kind": "场景", "name": "门房"})})).is_success

    async def episode(pid):
        key = (await http.post(pid + "/episodes", json={"number": 2, "title": "相遇"})).json()["id"]
        await http.post(
            f"/api/v1/episodes/{key}/shots?revision=1",
            json={"镜号": "A", "场": "S", "场次": {"title": "河岸"}, "动作": "撑伞", "净帧": 24},
        )
        uid = (await http.get("/api/v1/boards/" + key)).json()["rows"][0]["id"]
        return key, uid

    b, c = await episode(project)
    foreign, f = await episode(other)
    target = item + "/shots"
    rows = (await http.get(target)).json()
    assert [r["location"] for r in rows] == ["门前", "门前", "河岸"]
    a = rows[0]["board"]
    first, second = [p.split("/")[-1] for p in paths]

    async def link(add, remove, revs):
        return await http.put(target + "?revision=2", json={"add": add, "remove": remove, "revisions": revs})

    assert (await link([first, f], [], {a: 3, foreign: 2})).status_code == 409
    assert (await link([first, c], [], {a: 3, b: 1})).status_code == 409
    assert not any(s["basis"] for s in (await http.get(target)).json())
    assert (await http.put(paths[0] + "/resources?revision=3", json={"ids": [props[0]["id"]]})).is_success
    assert (await link([first, c], [], {a: 4, b: 2})).is_success
    assert (await link([second], [first], {a: 5})).is_success
    assert [s["basis"] for s in (await http.get(target)).json()] == [None, "手动关联", "手动关联"]
    assert (await catalog())[0]["uses"][0]["code"] == "A"
    assert (await http.put(item + "/archive?revision=2&archived=true")).is_success
    assert (await link([first], [], {a: 6})).status_code == 409


AI = "/api/v1/ai"


async def api_key(http, project, scope="deliver"):
    result = await http.post(project + "/api-keys", json={"name": "分镜助手", "scope": scope})
    assert result.status_code == 201, result.text
    return {"Authorization": "Bearer " + result.json()["secret"]}


@pytest.mark.anyio
async def test_ai_schema_and_key_boundaries(production):
    http, project, other, shots = production
    spec = (await http.get(AI + "/openapi.json")).json()
    ops = [o for path, v in spec["paths"].items() for o in v.values() if path.startswith(AI + "/")]
    assert len(ops) == len({o["operationId"] for o in ops}) == 18
    assert all(op["security"] for op in ops)
    assert all(p.startswith(AI + "/") for p in spec["paths"])
    assert (await http.get(AI + "/project")).status_code == 401
    access = await api_key(http, project, "read")
    foreign = await api_key(http, other)
    target = AI + "/shots/" + shots[0].split("/")[-1]
    assert (await http.get(target, headers=access)).json()["code"] == "A"
    assert (await http.get(target, headers=foreign)).status_code == 404
    assert (
        await http.post(
            AI + "/resources", headers={**access, "Idempotency-Key": "test"}, json={"name": "青衣", "kind": "人物"}
        )
    ).status_code == 403
    keys = await http.get(project + "/api-keys")
    assert access["Authorization"][7:] not in keys.text
    assert "digest" not in keys.text
    uid = keys.json()["items"][0]["id"]
    assert (await http.delete(other + "/api-keys/" + uid)).status_code == 404
    assert (await http.delete(project + "/api-keys/" + uid)).is_success
    assert (await http.get(target, headers=access)).status_code == 401
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=foreign) as bot:
        assert (await bot.get("/api/v1/accounts")).status_code == 401
        assert (await bot.post(other + "/api-keys", json={"name": "test"})).status_code == 401


@pytest.mark.anyio
async def test_ai_production_and_replay(production, tmp_path):
    from io import BytesIO

    import av
    from PIL import Image

    http, project, other, shots = production
    auth = await api_key(http, project)
    foreign = await api_key(http, other)

    async def get(path):
        res = await http.get(AI + path, headers=auth)
        assert res.is_success, res.text
        return res.json()

    async def post(path, key, status=200, **args):
        res = await http.post(AI + path, headers={**auth, "Idempotency-Key": key}, **args)
        assert res.status_code == status, res.text
        return res.json()

    ep = (await get("/project"))["episodes"][0]["id"]
    path = "/episodes/" + ep + "/shots"
    assert (await get(path + "?code=A"))["shots"][0]["id"] == shots[0].split("/")[-1]
    data = {"kind": "场景", "name": "渡口"}
    item = await post("/resources", "r1", json=data)
    assert item == await post("/resources", "r1", json=data)
    await post("/resources", "r1", 409, json={**data, "name": "外景"})
    png = BytesIO()
    Image.new("RGB", (48, 32), "teal").save(png, "PNG")
    img = ("定妆.png", png.getvalue())
    pictures = "/resources/" + item["id"] + "/photos?revision=1"
    await post(pictures, "photos", files=[("image", img), ("image", img)])
    ref = (await get("/resources?code=L01"))[0]
    assert len(ref["photos"]) == 2
    url = ref["photos"][0]["url"]
    assert (await http.get(url, headers=auth)).content == img[1]
    assert (await http.get(url, headers=foreign)).status_code == 404
    new = {
        "revision": 3,
        "resource_ids": [item["id"]],
        "shot": {"场": "S", "镜号": "C", "动作": "望向远方", "净帧": 48},
    }
    await post(path, "make", 404, json={**new, "resource_ids": [str(uuid4())]})
    shot = await post(path, "make", json=new)
    assert (await get("/shots/" + shot["id"]))["resources"] == [item["id"]]
    target = "/shots/" + shots[0].split("/")[-1]
    await post(target + "/resources", "link", json={"revision": 4, "resource_ids": [item["id"]]})
    assert (await get(target))["resources"] == [item["id"]]
    clip = BytesIO()
    with av.open(clip, "w", format="mp4") as out:
        codec = out.add_stream("mpeg4", rate=24)
        codec.cctx.width = codec.cctx.height = 32
        out.mux(codec.encode(av.VideoFrame(32, 32, "yuv420p")))
        out.mux(codec.encode(None))
    video = ("take.mp4", clip.getvalue())
    deliver = target + "/deliveries?revision="
    await post(deliver + "4", "upload", 409, files={"video": video})
    await post(deliver + "5", "upload", 422, files={"S": img, "video": ("bad.mp4", b"wrong")})
    assert not list((tmp_path / ep).glob("*"))
    uploads = {"S": img, "video": video}
    result = await post(deliver + "5", "upload", files=uploads)
    assert result == await post(deliver + "5", "upload", files=uploads)
    assert result == await get("/receipts/upload")
    assert (await http.get(AI + "/receipts/upload", headers=foreign)).status_code == 404
    await post(deliver + "5", "upload", 409, files={"S": img, "video": ("take.mp4", b"changed")})
    assert len((await get(target))["versions"]) == 2
    v = result["versions"][1]
    assert v["review"] == "待审核" and not v["active"]
    assert (await http.get(v["url"], headers=auth)).content == video[1]
    assert (await http.get(v["url"], headers=foreign)).status_code == 404
    assert (
        await http.post(
            shots[0] + "/versions/" + v["id"] + "/reviews?revision=6",
            json={"action": "退回返工", "message": "镜头太暗"},
        )
    ).is_success
    assert (await get(target))["feedback"][0]["message"] == "镜头太暗"
    await post(deliver + "7", "retry", 409, files={"video": video})
    res = await post(deliver + "7&replaces=" + v["id"], "retry", files={"video": video}, data={"note": "调整曝光"})
    assert res["versions"][0]["review"] == "待复审"
    assert len((await http.get(project + "/api-keys")).json()["recent"]) == 6
