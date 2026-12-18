"""Local Codex marketplace. Also bundled with the standalone installer."""

from __future__ import annotations

import json
from pathlib import Path

_MARKET = "zhiguang-local"
_PLUGIN = "drama-studio"
_ID = _PLUGIN + "@" + _MARKET
_PACKAGE = "plugins/" + _PLUGIN
_MANIFEST = _PACKAGE + "/.codex-plugin/plugin.json"
SKILL_DIR = _PACKAGE + "/skills"


def files(origin: str, version: str) -> dict[str, str]:
    title = "织光 · Drama Studio"
    marketplace = {
        "name": _MARKET,
        "interface": {"displayName": title},
        "plugins": [
            {
                "name": _PLUGIN,
                "source": {"source": "local", "path": "./" + _PACKAGE},
                "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                "category": "Productivity",
            }
        ],
    }
    manifest = {
        "name": _PLUGIN,
        "version": version,
        "description": "Inspect storyboards, prepare shots and deliver media to Drama Studio for human review.",
        "skills": "./skills/",
        "mcpServers": "./.mcp.json",
        "interface": {
            "displayName": title,
            "shortDescription": "Plan shots, check continuity and deliver takes for review.",
            "developerName": "Drama Studio",
            "brandColor": "#345448",
            "logo": "./assets/logo.svg",
            "composerIcon": "./assets/logo.svg",
        },
    }
    server = {"url": origin + "/api/v1/mcp", "bearer_token_env_var": "STUDIO_TOKEN", "tool_timeout_sec": 180}
    return {
        path: json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        for path, data in {
            ".agents/plugins/marketplace.json": marketplace,
            _MANIFEST: manifest,
            _PACKAGE + "/.mcp.json": {"mcpServers": {"drama_studio": server}},
        }.items()
    }


def _inventory(run, section, key, *args):
    # CLI output may contain other servers' credentials. Never include it in errors.
    try:
        data = json.loads(run("codex", *args, "list", "--json"))
        if section:
            rows = data.get(section) if isinstance(data, dict) else None
        else:
            rows = data
    except ValueError:
        rows = None
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or not isinstance(row.get(key), str) for row in rows
    ):
        raise RuntimeError("Codex returned an unreadable inventory. Update the Codex CLI and retry.")
    return rows


def _state(root, run):
    markets = [m for m in _inventory(run, "marketplaces", "name", "plugin", "marketplace") if m["name"] == _MARKET]
    if markets:
        source = markets[0].get("marketplaceSource") or {}
        if (
            len(markets) != 1
            or not isinstance(source, dict)
            or source.get("sourceType") != "local"
            or source.get("source") != str(root)
            or markets[0].get("root") != str(root)
        ):
            raise RuntimeError("Another Codex marketplace already uses the name zhiguang-local.")
    plugins = [
        p
        for p in _inventory(run, "installed", "pluginId", "plugin")
        if p["pluginId"].split("@")[0] == _PLUGIN or p["pluginId"].endswith("@" + _MARKET)
    ]
    if not plugins:
        return bool(markets), None
    plugin = plugins[0]
    if (
        len(plugins) != 1
        or not markets
        or plugin["pluginId"] != _ID
        or plugin.get("source") != {"source": "local", "path": str(root / _PACKAGE)}
    ):
        raise RuntimeError("A conflicting Codex plugin exists. Check the installed plugins before retrying.")
    return True, plugin


def apply(action: str, root: Path, run) -> None:
    if action not in {"install", "update", "uninstall"}:
        raise ValueError("Unknown Codex plugin action")
    root = root.resolve()
    registered, plugin = _state(root, run)
    # A manually removed marketplace can leave a live cached plugin that
    # "plugin list" can no longer attribute. Never adopt or delete that server.
    if not plugin and any(s["name"] == "drama_studio" for s in _inventory(run, None, "name", "mcp")):
        raise RuntimeError("A Codex MCP server named drama_studio is already configured. Resolve the conflict first.")
    if action == "uninstall":
        # Removing just the marketplace leaves the active plugin cache and config behind.
        if plugin:
            run("codex", "plugin", "remove", _ID)
        if registered:
            run("codex", "plugin", "marketplace", "remove", _MARKET)
        if _state(root, run) != (False, None):
            raise RuntimeError("Codex still reports the plugin or marketplace as installed.")
        return

    version = json.loads((root / _MANIFEST).read_text(encoding="utf-8"))["version"]
    if plugin and plugin.get("enabled") is False:
        raise RuntimeError("The Codex plugin is disabled. Enable it in Codex before updating.")
    if not registered:
        run("codex", "plugin", "marketplace", "add", str(root))
    try:
        # A local marketplace is read directly. Re-adding refreshes the active version and cache.
        run("codex", "plugin", "add", _ID)
        _, installed = _state(root, run)
        if not installed or installed.get("version") != version or installed.get("enabled") is not True:
            raise RuntimeError("Codex did not enable the requested plugin version.")
    except RuntimeError:
        if not registered:
            apply("uninstall", root, run)
        raise
