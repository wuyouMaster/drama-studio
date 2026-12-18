"""Exercise attachments without promoting them to shot versions or publishing them."""

import pytest

pytest_plugins = ["test_library"]
pytestmark = pytest.mark.anyio


async def test_batch_retry_access_and_preserved_versions(library, tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path))
    http, _ = library
    projects = "/api/v1/projects/"
    a, b = [
        (await http.post(projects.rstrip("/"), json={"title": title, "first_episode": "Opening"})).json()
        for title in ("Cloud", "River")
    ]
    board = a["episode"]
    path = projects + a["id"] + "/materials"
    other = projects + b["id"] + "/materials"
    (
        await http.post(
            f"/api/v1/episodes/{board}/shots?revision=1",
            json={"场": "A", "场次": {"title": "Hall"}, "镜号": "01", "净帧": 24, "动作": "Turn"},
        )
    ).raise_for_status()
    shot = (await http.get(path)).raise_for_status().json()["shots"][0]["id"]
    link = {"board": board, "shot": shot, "label": "Alternate"}
    text = ("files", ("scene.srt", b"01:00:00"))
    graph = ("files", ("nodes.json", b'{"nodes":[]}'))
    assert (await http.post(other, data=link, files=[text])).status_code == 404
    assert (await http.post(other, data={**link, "board": b["episode"]}, files=[text])).status_code == 404
    for bad in ("file.html", "bad.png", "bad.json", "../unsafe.txt"):
        assert (await http.post(path, data=link, files=[text, ("files", (bad, b"not a picture"))])).status_code == 422
    assert not (await http.get(path)).json()["items"]
    assert not list((tmp_path / ".production").glob("*/*"))
    upload = (await http.post(path, data=link, files=[text, graph, text])).raise_for_status().json()
    assert upload["created"] == 2
    assert (await http.post(path, data=link, files=[text, graph])).json()["created"] == 0
    items = (await http.get(path)).raise_for_status().json()["items"]
    assert len(items) == 2 and {f["kind"] for f in items} == {"document", "workflow"}
    for item in items:
        assert item["board"] == board and item["shot"] == shot and item["code"] == "01"
        f = (await http.get(item["url"])).raise_for_status()
        assert "attachment" in f.headers["content-disposition"]
        assert f.content == dict([text[1], graph[1]])[item["name"]]
        assert (await http.get(item["url"].replace(path, other))).status_code == 404
    info = (await http.get(projects + a["id"] + "/overview")).json()["shots"][0]
    assert info["versions"] == 0 and not info["adopted"] and info["extras"] == 2
    assert (await http.post(path, data=link, files=[("files", ("scene.srt", b"new"))])).json()["created"] == 1
    assert len((await http.get(path)).json()["items"]) == 3


async def test_demo_file_cleanup(library, tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path))
    http, _ = library
    pid = (await http.post("/api/v1/demo")).raise_for_status().json()["id"]
    path = f"/api/v1/projects/{pid}/materials"
    receipt = (await http.post(path, files={"files": ("subtitles.txt", b"subtitle")})).raise_for_status().json()
    uid = receipt["files"][0]["id"]
    assert (tmp_path / ".production" / uid).is_dir()
    (await http.delete("/api/v1/demo/" + pid)).raise_for_status()
    assert not (tmp_path / ".production" / uid).exists()
