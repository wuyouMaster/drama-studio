"""Local marketplace adapter for the Claude Code CLI. Bundled with the desktop installer."""

from __future__ import annotations

import json
from pathlib import Path

_MARKET = "zhiguang-local"
_PLUGIN = "drama-studio"
_ID = _PLUGIN + "@" + _MARKET
_PACKAGE = "plugins/" + _PLUGIN
SKILL_DIR = _PACKAGE + "/skills"


def files(origin: str, version: str) -> dict[str, str]:
    owner = {"name": "Drama Studio"}
    description = "Inspect storyboards, prepare shots and deliver media to Drama Studio for human review."
    marketplace = {
        "name": _MARKET,
        "owner": owner,
        "description": "Local marketplace for the official Drama Studio plugin.",
        "plugins": [{"name": _PLUGIN, "source": "./" + _PACKAGE, "description": description}],
    }
    manifest = {"name": _PLUGIN, "version": version, "author": owner, "description": description}
    server = {
        "type": "http",
        "url": origin + "/api/v1/mcp",
        "headers": {"Authorization": "Bearer ${STUDIO_TOKEN}"},
    }
    return {
        name: json.dumps(value, indent=2, ensure_ascii=False) + "\n"
        for name, value in {
            ".claude-plugin/marketplace.json": marketplace,
            _PACKAGE + "/.claude-plugin/plugin.json": manifest,
            _PACKAGE + "/.mcp.json": {"mcpServers": {"drama_studio": server}},
        }.items()
    }


def _inventory(run, field, *args):
    # The inventory can include credentials for other plugins. Do not log it.
    try:
        rows = json.loads(run("claude", "plugin", *args, "list", "--json"))
    except ValueError:
        rows = None
    if not isinstance(rows, list) or any(not isinstance(r, dict) or not isinstance(r.get(field), str) for r in rows):
        raise RuntimeError("Claude Code returned an unreadable plugin inventory. Update the Claude CLI and retry.")
    return rows


def _state(root, run):
    markets = [m for m in _inventory(run, "name", "marketplace") if m["name"] == _MARKET]
    if markets:
        source = markets[0]
        if len(markets) != 1 or source.get("source") != "directory" or source.get("path") != str(root):
            raise RuntimeError("Another Claude Code marketplace already uses the name zhiguang-local.")
    entries = [
        item
        for item in _inventory(run, "id")
        if item["id"].split("@")[0] == _PLUGIN or item["id"].endswith("@" + _MARKET)
    ]
    if not entries:
        return bool(markets), None
    plugin = entries[0]
    if (
        len(entries) != 1
        or not markets
        or plugin["id"] != _ID
        or plugin.get("scope") != "user"
        or plugin.get("readFromFolder", str(root / _PACKAGE)) != str(root / _PACKAGE)
    ):
        raise RuntimeError("A conflicting Claude Code plugin or scope exists. Check the plugin list before retrying.")
    return True, plugin


def apply(action: str, root: Path, run) -> None:
    if action not in {"install", "update", "uninstall"}:
        raise ValueError("Unknown Claude Code plugin action")
    root = root.resolve()
    registered, plugin = _state(root, run)
    if action == "uninstall":
        if plugin:
            run("claude", "plugin", "uninstall", _ID, "--scope", "user", "--keep-data")
        if registered:
            run("claude", "plugin", "marketplace", "remove", _MARKET, "--scope", "user")
        if _state(root, run) != (False, None):
            raise RuntimeError("Claude Code still reports the plugin or marketplace as installed.")
        return

    version = json.loads((root / _PACKAGE / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
    if not registered:
        run("claude", "plugin", "marketplace", "add", str(root), "--scope", "user")
    try:
        if plugin:
            run("claude", "plugin", "marketplace", "update", _MARKET)
            run("claude", "plugin", "update", _ID, "--scope", "user")
        else:
            run("claude", "plugin", "install", _ID, "--scope", "user")
        _, installed = _state(root, run)
        if not installed or installed.get("version") != version:
            raise RuntimeError("Claude Code did not register the requested plugin version.")
    except RuntimeError:
        if not registered:
            # Only undo the new registration if the CLI still points to our directory.
            apply("uninstall", root, run)
        raise
