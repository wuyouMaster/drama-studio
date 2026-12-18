import json

import pytest

from app.plugin_clients import codex

MARKET = "zhiguang-local"
PLUGIN = "drama-studio@" + MARKET


def test_codex_layout_and_token_reference(monkeypatch):
    monkeypatch.setenv("STUDIO_TOKEN", "do-not-package")
    files = codex.files("https://studio.example:8123", "2.1.0")
    assert "do-not-package" not in str(files)
    market = json.loads(files[".agents/plugins/marketplace.json"])
    assert market["name"] == MARKET and len(market["plugins"]) == 1
    item = market["plugins"][0]
    assert item["name"] == "drama-studio" and item["source"]["source"] == "local"
    package = item["source"]["path"].removeprefix("./")
    manifest = json.loads(files[package + "/.codex-plugin/plugin.json"])
    assert manifest["name"] == item["name"] and manifest["version"] == "2.1.0"
    assert codex.SKILL_DIR == package + "/" + manifest["skills"].strip("./")
    servers = json.loads(files[package + "/" + manifest["mcpServers"].removeprefix("./")])["mcpServers"]
    assert servers == {
        "drama_studio": {
            "url": "https://studio.example:8123/api/v1/mcp",
            "bearer_token_env_var": "STUDIO_TOKEN",
            "tool_timeout_sec": 180,
        }
    }


def marketplace(path):
    return {"name": MARKET, "root": path, "marketplaceSource": {"sourceType": "local", "source": path}}


@pytest.mark.parametrize(
    ("markets", "plugins", "servers"),
    [
        ([marketplace("/another")], [], []),
        ([{"name": MARKET, "marketplaceSource": {"sourceType": "git"}}], [], []),
        ([], [{"pluginId": "drama-studio@other"}], []),
        ([], [{"pluginId": PLUGIN}], []),
        (None, [{"pluginId": "another@" + MARKET}], []),
        (None, [{"pluginId": PLUGIN, "source": {"source": "local", "path": "/other"}}], []),
        ([], [], [{"name": "drama_studio"}]),
        ([], [], {"unrecognized": "private-only"}),
    ],
)
def test_conflict_stops_before_changes(tmp_path, markets, plugins, servers):
    def only_inventory(*args):
        assert args[0] == "codex" and args[-2:] == ("list", "--json")
        if args[1] == "mcp":
            return json.dumps(servers)
        if "marketplace" in args:
            return json.dumps({"marketplaces": [marketplace(str(tmp_path.resolve()))] if markets is None else markets})
        return json.dumps({"installed": plugins})

    for action in ("install", "update", "uninstall"):
        with pytest.raises(RuntimeError, match="Codex") as exc:
            codex.apply(action, tmp_path, only_inventory)
        assert "private-only" not in str(exc.value)


def test_interrupted_install_cleans_up_only_owned_registration(tmp_path):
    for name, text in codex.files("https://studio.example", "1.0.0").items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    markets = []
    changes = []

    def run(cli, *args):
        assert cli == "codex"
        if args == ("plugin", "marketplace", "list", "--json"):
            return json.dumps({"marketplaces": markets})
        if args == ("plugin", "list", "--json"):
            return json.dumps({"installed": []})
        if args == ("mcp", "list", "--json"):
            return "[]"
        changes.append(args)
        if args == ("plugin", "marketplace", "add", str(tmp_path.resolve())):
            markets.append(marketplace(args[-1]))
        elif args == ("plugin", "add", PLUGIN):
            raise RuntimeError("interrupted")
        elif args == ("plugin", "marketplace", "remove", MARKET):
            markets.clear()
        else:
            pytest.fail("unexpected command")

    with pytest.raises(RuntimeError, match="interrupted"):
        codex.apply("install", tmp_path, run)
    assert not markets and len(changes) == 3
