"""Exercise the distributed plugin artifacts and the local manager without touching a real client."""

import json
import subprocess
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import httpx
import pytest

from app import agent_skills, native_plugins
from app.main import app
from app.plugin_clients import manager

URL = "/api/v1/ai/plugins"
SITE = "http://127.0.0.1:8080"
SECRET = "not-for-distribution"
ACTIONS = ("install", "update", "uninstall")


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("STUDIO_TOKEN", SECRET)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(app, "state", SimpleNamespace(https_host="studio.example:8443"))


def unpack(data):
    with ZipFile(BytesIO(data)) as z:
        files = {name: z.read(name) for name in z.namelist()}
        assert len(files) == len(z.namelist())
        assert all(SECRET.encode() not in body for body in files.values())
        return files


@pytest.mark.anyio
@pytest.mark.parametrize("client", ["codex", "claude", "antigravity"])
async def test_published_manager_and_launchers(client, tmp_path):
    route = f"{URL}/{client}"
    headers = {"Authorization": "Bearer " + SECRET, "X-Forwarded-Host": "elsewhere.example"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=SITE, headers=headers) as http:
        response = (await http.get(route)).raise_for_status()
        metadata = response.json()
        assert SECRET not in response.text and metadata["client"] == client
        assert metadata["origin"] == SITE and metadata["skills"] == 9
        assert set(metadata["sha256"]) == {"manager.pyz", "native.zip", *(action + ".zip" for action in ACTIONS)}
        artifacts = {}
        for name, checksum in metadata["sha256"].items():
            download = (await http.get(f"{route}/{name}")).raise_for_status()
            assert download.headers["x-content-type-options"] == "nosniff"
            assert download.headers["content-disposition"].endswith(f'{client}-{metadata["version"]}-{name}"')
            assert sha256(download.content).hexdigest() == checksum
            artifacts[name] = download.content

    notice = (Path(__file__).resolve().parents[1] / "LICENSE").read_bytes()
    for action in ACTIONS:
        data = artifacts[action + ".zip"]
        buttons = unpack(data)
        assert set(buttons) == {"LICENSE", "studio-plugin.pyz", action + ".command", action + ".cmd"}
        assert buttons["LICENSE"] == notice
        assert buttons["studio-plugin.pyz"] == artifacts["manager.pyz"]
        for suffix in (".command", ".cmd"):
            assert metadata["sha256"]["manager.pyz"].encode() in buttons[action + suffix]
            assert f"-I studio-plugin.pyz {action}".encode() in buttons[action + suffix]
        with ZipFile(BytesIO(data)) as z:
            assert z.getinfo(action + ".command").external_attr >> 16 & 0o100

    pyz = unpack(artifacts["manager.pyz"])
    assert set(pyz) == {"LICENSE", "__main__.py", "client.py", "bundle.json", "native.zip"}
    assert pyz["LICENSE"] == notice
    assert pyz["native.zip"] == artifacts["native.zip"]
    assert pyz["client.py"] == native_plugins.source(client + ".py")
    assert pyz["__main__.py"] == native_plugins.source("manager.py")
    path = tmp_path / "studio-plugin.pyz"
    path.write_bytes(artifacts["manager.pyz"])
    spec, files = manager.read_bundle(path)
    assert spec == {
        "client": client,
        "origin": SITE,
        "version": metadata["version"],
        "sha256": metadata["sha256"]["native.zip"],
    }
    assert files == unpack(artifacts["native.zip"])
    prefix = "" if client == "antigravity" else "plugins/drama-studio/"
    assert files["LICENSE"] == files[prefix + "LICENSE"] == notice
    for name, _, body in agent_skills.sources():
        assert files[f"{prefix}skills/{name}/SKILL.md"] == body
    assert sum(p.endswith("/SKILL.md") for p in files) == 9
    config = files[prefix + ("mcp_config.json" if client == "antigravity" else ".mcp.json")]
    assert (SITE + "/api/v1/mcp").encode() in config and b"STUDIO_TOKEN" in config
    assert not any(b"elsewhere.example" in body or str(tmp_path).encode() in body for body in files.values())


@pytest.mark.anyio
async def test_requested_site_and_artifact_are_constrained():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=SITE) as http:
        for host in ("untrusted.example", "127.0.0.1.example", "localhost:0", "127.0.0.1:65536", "studio.example"):
            assert (await http.get(URL + "/codex/install.zip", headers={"Host": host})).status_code == 400
        res = await http.get(
            URL + "/codex/native.zip?origin=https://other.example",
            headers={"Host": "studio.example:8443", "X-Forwarded-Proto": "http"},
        )
        config = unpack(res.raise_for_status().content)["plugins/drama-studio/.mcp.json"]
        assert b"https://studio.example:8443/api/v1/mcp" in config and b"other.example" not in config
        for suffix in ("other", "unknown/update.zip", "claude/publish.zip", "codex/install%2Fother.zip"):
            assert (await http.get(f"{URL}/{suffix}")).status_code == 404


def test_corrupt_or_unsafe_nested_archive_fails_before_install(tmp_path):
    _, pyz = native_plugins.package("claude", SITE)
    source = unpack(pyz)
    source["native.zip"] = native_plugins.archive({"../outside": b"unexpected"})
    path = tmp_path / "manager.pyz"
    path.write_bytes(native_plugins.archive(source))
    with pytest.raises(RuntimeError, match="Invalid installer"):
        manager.read_bundle(path)
    metadata = json.loads(source["bundle.json"])
    metadata["sha256"] = sha256(source["native.zip"]).hexdigest()
    path.write_bytes(native_plugins.archive({**source, "bundle.json": json.dumps(metadata).encode()}))
    with pytest.raises(RuntimeError, match="Invalid plugin archive"):
        manager.read_bundle(path)


@pytest.fixture
def local(tmp_path, monkeypatch):
    folder = tmp_path.resolve() / ".zhiguang/plugins/codex"
    calls = []
    monkeypatch.setattr(manager, "runner", lambda tool: None)

    def apply(action, root, run):
        assert root == folder / "drama-studio"
        calls.append((action, (root / "plugin.json").read_text()))

    adapter = SimpleNamespace(apply=apply)

    def invoke(action, version="1.0.0", site=SITE):
        spec = {"client": "codex", "origin": site, "version": version}
        files = {"plugin.json": version.encode(), "skills/zhiguang/SKILL.md": b"unchanged"}
        manager.manage(action, spec, files, adapter)

    return invoke, folder, calls, adapter


def test_manager_lifecycle_preserves_unrelated_files(local, tmp_path, capsys):
    invoke, folder, calls, _ = local
    unrelated = tmp_path / "project.md"
    unrelated.write_text("safe")
    with pytest.raises(RuntimeError):
        invoke("update")
    invoke("install")
    invoke("install")
    assert calls == [("install", "1.0.0")]
    invoke("update", "1.10.0")
    invoke("status")
    with pytest.raises(RuntimeError):
        invoke("update", "1.9.0")
    assert (folder / "drama-studio/plugin.json").read_text() == "1.10.0"
    receipt = (folder / "receipt.json").read_text()
    assert json.loads(receipt)["version"] == "1.10.0" and SECRET not in receipt
    invoke("uninstall")
    invoke("uninstall")
    assert calls[-1] == ("uninstall", "1.10.0") and len(calls) == 3
    assert not (folder / "receipt.json").exists() and not (folder / "drama-studio").exists()
    assert unrelated.read_text() == "safe" and SECRET not in capsys.readouterr().out


@pytest.mark.parametrize("change", ["site", "profile", "unmanaged", "edited", "extra", "symlink"])
def test_conflicts_block_both_update_and_removal(local, change, monkeypatch, tmp_path):
    invoke, folder, calls, _ = local
    invoke("install")
    root = folder / "drama-studio"
    site = SITE
    if change == "site":
        site = "https://other.example"
    elif change == "profile":
        monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    elif change == "unmanaged":
        (folder / "receipt.json").unlink()
    elif change == "edited":
        (root / "plugin.json").write_text("custom")
    elif change == "extra":
        (root / "notes.txt").write_text("custom")
    else:
        (root / "link").symlink_to(tmp_path / "missing")
    for action in ("update", "uninstall"):
        with pytest.raises(RuntimeError):
            invoke(action, "2.0.0", site)
    assert calls == [("install", "1.0.0")]
    assert (root / "plugin.json").read_text() == ("custom" if change == "edited" else "1.0.0")


def test_interrupted_refresh_restores_source_receipt_and_client(local):
    invoke, folder, calls, adapter = local
    invoke("install")
    original = (folder / "receipt.json").read_bytes()
    apply = adapter.apply

    def fail_update(action, root, run):
        apply(action, root, run)
        if action == "update":
            raise RuntimeError("refresh interrupted")

    adapter.apply = fail_update
    with pytest.raises(RuntimeError, match="refresh interrupted"):
        invoke("update", "2.0.0")
    assert calls[-2:] == [("update", "2.0.0"), ("install", "1.0.0")]
    assert (folder / "receipt.json").read_bytes() == original
    assert (folder / "drama-studio/plugin.json").read_text() == "1.0.0"
    assert not (folder / "previous").exists()
    invoke("uninstall")


def test_cli_cannot_leak_token_or_inventory(monkeypatch, capsys):
    monkeypatch.setattr(manager.shutil, "which", lambda _: "codex")

    def fake_cli(cmd, **kwargs):
        assert "STUDIO_TOKEN" not in kwargs["env"]
        assert Path(kwargs["cwd"]) != Path.cwd()
        return subprocess.CompletedProcess(cmd, 1, stdout=SECRET.encode(), stderr=SECRET.encode())

    monkeypatch.setattr(manager.subprocess, "run", fake_cli)
    with pytest.raises(RuntimeError) as error:
        manager.runner("codex")("codex", "plugin", "list", "--json")
    output = capsys.readouterr()
    assert SECRET not in str(error.value) + output.out + output.err


def test_first_install_only_undoes_its_own_registration(local, monkeypatch):
    invoke, folder, calls, adapter = local
    root = folder / "drama-studio"
    record = folder / "receipt.json"

    def reject(action, root, run):
        assert action == "install"
        raise RuntimeError("plugin belongs to another marketplace")

    with monkeypatch.context() as blocked:
        blocked.setattr(adapter, "apply", reject)
        with pytest.raises(RuntimeError, match="another marketplace"):
            invoke("install")
        assert not root.exists() and not record.exists()

    def disk_full(source, destination):
        assert destination == record
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", disk_full)
    with pytest.raises(OSError, match="disk full"):
        invoke("install")
    assert calls == [("install", "1.0.0"), ("uninstall", "1.0.0")]
    assert not root.exists() and not record.exists()


def test_explicit_invalid_profile_does_not_fall_back_to_default(local, tmp_path, monkeypatch):
    invoke, folder, calls, _ = local
    for config in ("relative", str(tmp_path / "missing")):
        monkeypatch.setenv("CODEX_HOME", config)
        with pytest.raises(RuntimeError, match="CODEX_HOME"):
            invoke("install")
    assert not calls and not folder.exists()


def test_busy_manager_and_unfinished_backup_block_updates(local):
    invoke, folder, calls, _ = local
    invoke("install")
    with manager.locked(folder), pytest.raises(RuntimeError, match="already running"):
        invoke("update")
    backup = folder / "previous"
    backup.mkdir()
    with pytest.raises(RuntimeError, match="interrupted"):
        invoke("update")
    assert calls == [("install", "1.0.0")] and backup.exists()
