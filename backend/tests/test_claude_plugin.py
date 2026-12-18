"""Claude Code marketplace ownership and lifecycle using the CLI's JSON contracts."""

import json

import pytest

from app.plugin_clients import claude

MARKET = "zhiguang-local"
PLUGIN = "drama-studio@zhiguang-local"


def test_claude_marketplace_and_mcp():
    files = claude.files("https://studio.example:8123", "2.0.1")
    marketplace = json.loads(files[".claude-plugin/marketplace.json"])
    assert marketplace["name"] == MARKET
    assert len(marketplace["plugins"]) == 1
    package = marketplace["plugins"][0]["source"].removeprefix("./")
    assert claude.SKILL_DIR == package + "/skills"
    manifest = json.loads(files[package + "/.claude-plugin/plugin.json"])
    assert manifest["name"] == "drama-studio" and manifest["version"] == "2.0.1"
    servers = json.loads(files[package + "/.mcp.json"])["mcpServers"]
    assert servers == {
        "drama_studio": {
            "type": "http",
            "url": "https://studio.example:8123/api/v1/mcp",
            "headers": {"Authorization": "Bearer ${STUDIO_TOKEN}"},
        }
    }


@pytest.mark.parametrize(
    ("markets", "plugins"),
    [
        ([{"name": MARKET, "source": "directory", "path": "/another/marketplace"}], []),
        ([{"name": MARKET, "source": "github"}], []),
        ([], [{"id": "drama-studio@another"}]),
        ([], [{"id": PLUGIN, "scope": "user"}]),
        (None, [{"id": PLUGIN, "scope": "project"}]),
        (None, [{"id": PLUGIN, "scope": "user", "readFromFolder": "/different"}]),
        (None, [{"id": "another@" + MARKET, "scope": "user"}]),
        ({"unexpected": True}, []),
    ],
)
def test_conflict_never_modifies_the_cli(tmp_path, markets, plugins):
    if markets is None:
        markets = [{"name": MARKET, "source": "directory", "path": str(tmp_path.resolve())}]

    def only_inventory(*args):
        assert args[:2] == ("claude", "plugin") and args[-2:] == ("list", "--json")
        return json.dumps(markets if "marketplace" in args else plugins)

    for action in ("install", "update", "uninstall"):
        with pytest.raises(RuntimeError, match="Claude Code"):
            claude.apply(action, tmp_path, only_inventory)


def test_failed_new_install_removes_only_its_marketplace(tmp_path):
    for name, content in claude.files("https://studio.example", "1.2.0").items():
        file = tmp_path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
    markets = []
    changes = []

    def run(binary, command, *args):
        assert (binary, command) == ("claude", "plugin")
        if args == ("marketplace", "list", "--json"):
            return json.dumps(markets)
        if args == ("list", "--json"):
            return "[]"
        changes.append(args)
        if args == ("marketplace", "add", str(tmp_path.resolve()), "--scope", "user"):
            markets.append({"name": MARKET, "source": "directory", "path": str(tmp_path.resolve())})
        elif args == ("install", PLUGIN, "--scope", "user"):
            raise RuntimeError("simulated interruption")
        elif args == ("marketplace", "remove", MARKET, "--scope", "user"):
            markets.clear()
        else:
            pytest.fail("unexpected command")

    with pytest.raises(RuntimeError, match="interruption"):
        claude.apply("install", tmp_path, run)
    assert not markets and len(changes) == 3
