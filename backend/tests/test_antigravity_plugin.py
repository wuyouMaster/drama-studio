"""Contract tests for the managed copy owned by the agy CLI."""

import json
import shutil

import pytest

from app.plugin_clients import antigravity


def test_antigravity_native_configuration():
    files = antigravity.files("https://studio.example:8443", "2.1.0")
    manifest = json.loads(files["plugin.json"])
    assert manifest["name"] == "drama-studio" and manifest["version"] == "2.1.0"
    assert manifest["logo"] == "assets/logo.svg"
    assert antigravity.SKILL_DIR == "skills"
    server = json.loads(files["mcp_config.json"])["mcpServers"]["drama_studio"]
    assert server["serverUrl"] == "https://studio.example:8443/api/v1/mcp"
    assert server["headers"] == {"Authorization": "Bearer ${STUDIO_TOKEN}"}
    assert [v["name"] for v in server["variables"]] == ["STUDIO_TOKEN"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    dest = tmp_path / ".gemini" / "config" / "plugins" / "drama-studio"
    root = tmp_path / "managed" / "drama-studio"
    root.mkdir(parents=True)
    (root / "plugin.json").write_text('{"version":"1.0.0"}')
    calls = []

    def run(*args):
        assert args[:2] == ("agy", "plugin")
        if args[2:] == ("list", "--json"):
            if not (dest / "plugin.json").exists():
                return "[]"
            return json.dumps([{"name": dest.name, "path": str(dest), "source": "antigravity", "enabled": False}])
        calls.append(args[2])
        if args[2:] == ("validate", "--strict", str(root)):
            return ""
        if args[2:] == ("install", str(root)):
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(root, dest)
            return ""
        if args[2:] == ("uninstall", dest.name):
            shutil.rmtree(dest)
            return ""
        pytest.fail("Unexpected agy command")

    return root, dest, calls, run


def test_antigravity_upgrade_and_uninstall(client):
    root, dest, calls, run = client
    antigravity.apply("install", root, run)
    root.rename(root.parent / "previous")
    root.mkdir()
    (root / "plugin.json").write_text('{"version":"2.1.0"}')
    antigravity.apply("update", root, run)
    assert json.loads((dest / "plugin.json").read_text())["version"] == "2.1.0"
    antigravity.apply("update", root, run)
    assert calls == ["validate", "install", "validate", "install"]
    antigravity.apply("uninstall", root, run)
    antigravity.apply("uninstall", root, run)
    assert not dest.exists() and calls.count("uninstall") == 1


@pytest.mark.parametrize("conflict", ["unknown", "unlisted", "added", "modified", "linked"])
def test_antigravity_preserves_unmanaged_files(client, conflict):
    root, dest, calls, run = client
    shutil.copytree(root, dest)
    if conflict == "unlisted":
        (dest / "plugin.json").unlink()
    elif conflict == "added":
        (dest / "custom.md").write_text("custom")
    elif conflict == "modified":
        (dest / "plugin.json").write_text('{"version":"1.0.1"}')
    elif conflict == "linked":
        (dest / "plugin.json").unlink()
        (dest / "plugin.json").symlink_to(root / "plugin.json")
    shutil.copytree(root, root.parent / "previous")
    for action in ["install"] if conflict == "unknown" else ["install", "update", "uninstall"]:
        with pytest.raises(RuntimeError, match="Antigravity"):
            antigravity.apply(action, root, run)
    assert dest.exists() and not calls
