"""Exercise the packaged demo without a source project, a worker or external services."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_library import api_key

from app import demo_files, playback, storage
from app.models import Account, ApiKey, Board, Project

pytest_plugins = ["test_library"]
pytestmark = pytest.mark.anyio
DEMO = "/api/v1/demo"
PROJECTS = "/api/v1/projects"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    path = tmp_path / "demo-media"
    monkeypatch.setenv("MEDIA_DIR", str(path))
    return path


async def test_edit_review_and_clear_demo(library, folder, monkeypatch):
    http, db = library
    other = (await http.post(PROJECTS, json={"title": "潮汐线", "first_episode": "我的项目"})).json()
    original = folder / other["episode"] / "user.mp4"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"private")
    assert (await http.get(DEMO + "/cover")).content[8:12] == b"WEBP"
    assert (await http.delete(DEMO + "/" + other["id"])).status_code == 404
    result = await http.post(DEMO, json={"locale": "zh-CN"})
    assert result.is_success and result.json()["created"]
    pid = result.json()["id"]
    route = PROJECTS + "/" + pid
    clear = DEMO + "/" + pid
    project = next(p for p in (await http.get(PROJECTS)).json() if p["is_demo"])
    assert project["id"] == pid and project["title"] == "潮汐线"
    assert (project["resources"], project["tasks"], project["finished"]) == (16, 24, 17)
    assert [(e["shots"], e["pairs"], e["videos"]) for e in project["episodes"]] == [(36, 32, 24), (30, 19, 8)]
    queue = (await http.get(route + "/reviews")).json()["shots"]
    b03 = next(s for s in queue if s["number"] == 1 and s["code"] == "B03")
    new, old = b03["videos"]
    assert new["review"] == "待复审" and new["replaces"] == old["id"] and old["events"]
    assert b03["resources"] and new["asset"] != old["asset"]
    asset = "/api/v1/assets/" + new["asset"]
    sample = await http.get(asset, headers={"Range": "bytes=0-31"})
    assert sample.status_code == 206 and sample.content[4:8] == b"ftyp"
    collection = (await http.get(route + "/resources")).json()["items"]
    card = next(c for c in collection if c["photos"])
    photo = f"/api/v1/resources/{card['id']}/photos/{card['photos'][0]['id']}"
    assert (await http.get(photo + "?thumb=true")).content[8:12] == b"WEBP"
    version = f"/api/v1/episodes/{b03['board']}/shots/{b03['id']}/versions/{new['id']}"
    assert (await http.post(version + "/reviews?revision=1", json={"action": "通过并采用"})).is_success
    assert (await http.put(route + "?revision=1", json={"title": "试映"})).is_success
    await api_key(http, route)
    assert (await http.put(route + "/archive?revision=2&archived=true")).is_success
    assert (await http.post(DEMO, json={"locale": "en"})).json() == {"created": False, "id": pid}
    assert db.get(Project, pid).title == "试映"
    db.commit()
    with monkeypatch.context() as patch:
        patch.setattr(playback, "try_lock_project", lambda *args: False)
        assert (await http.delete(clear)).status_code == 409
    assert (await http.get(asset)).is_success
    result = await http.delete(clear)
    assert result.is_success, result.text
    assert (await http.get(asset)).status_code == 404 and (await http.get(photo)).status_code == 404
    assert not db.scalar(select(ApiKey.id).where(ApiKey.project_id == pid))
    assert not db.scalar(select(Board.id).where(Board.project_id == pid))
    assert list(folder.iterdir()) == [original.parent] and original.read_bytes() == b"private"
    db.commit()
    new_pid = (await http.post(DEMO, json={"locale": "en"})).json()["id"]
    assert new_pid != pid and (await http.delete(clear)).status_code == 404
    assert db.get(Project, new_pid).title == "Tide Line"


async def test_demo_local_even_with_direct_oss(library, folder, monkeypatch):
    http, _ = library
    config = storage.Settings(mode="oss", direct=True)
    monkeypatch.setattr(storage, "settings", lambda: config)
    pid = (await http.post(DEMO)).json()["id"]
    route = PROJECTS + "/" + pid
    file = {"name": "test.webp", "slot": "image", "size": 120}
    plan = await http.post("/api/v1/storage/uploads", json={"project": pid, "files": [file]})
    assert plan.json()["uploads"] == []
    staged = await http.post("/api/v1/storage/transfers", json={"project": pid, "file": file, "md5": ["0" * 32]})
    assert staged.is_success, staged.text
    partial = folder / ".transfers" / staged.json()["id"]
    assert partial.is_file()
    metadata = {"metadata": json.dumps({"name": "云", "code": "test", "kind": "场景"})}
    picture = (demo_files.BUNDLE / "train.webp").read_bytes()
    added = await http.post(route + "/resources", data=metadata, files={"image": ("file.webp", picture)})
    assert added.is_success, added.text
    ref = folder / "resources" / added.json()["id"]
    assert list(ref.iterdir())
    ep = (await http.post(route + "/episodes", json={"number": 3, "title": "尾声"})).json()["id"]
    extra = folder / ep
    extra.mkdir()
    (extra / "new").touch()
    assert (await http.delete(DEMO + "/" + pid)).is_success
    assert not any(p.exists() for p in (partial, ref, extra))


async def test_demo_access_rollback_and_path_safety(library, folder, monkeypatch):
    http, db = library
    user = db.scalar(select(Account).where(Account.name == "制片测试"))
    user.admin = False
    db.commit()
    assert (await http.get(DEMO + "/cover")).status_code == 403
    assert (await http.post(DEMO)).status_code == 403
    assert (await http.delete(f"{DEMO}/{uuid4()}")).status_code == 403
    user.admin = True
    db.commit()
    with monkeypatch.context() as patch:
        patch.setattr(demo_files, "FILES", (*demo_files.FILES, "absent.mp4"))
        assert (await http.post(DEMO)).status_code == 503
    assert not list(folder.iterdir())
    assert not db.scalar(select(Project.id).where(Project.is_demo))
    db.commit()
    pid = (await http.post(DEMO)).json()["id"]
    key = db.scalar(select(Board.id).where(Board.project_id == pid))
    db.commit()
    path = folder / key
    safe = path.rename(folder / "elsewhere")
    path.symlink_to(safe, target_is_directory=True)
    assert (await http.delete(DEMO + "/" + pid)).status_code == 409
    assert (safe / "train.webp").is_file() and db.get(Project, pid).is_demo
