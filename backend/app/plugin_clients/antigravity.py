"""Antigravity's CLI copies a local plugin into the user's plugin directory."""

from __future__ import annotations

import json
import os
from pathlib import Path

_PLUGIN = "drama-studio"
SKILL_DIR = "skills"


def files(origin: str, version: str) -> dict[str, str]:
    manifest = {
        "name": _PLUGIN,
        "version": version,
        "displayName": "织光 · Drama Studio",
        "description": "Inspect storyboards, prepare shots and deliver media to Drama Studio for human review.",
        "logo": "assets/logo.svg",
        "suggestedPrompts": ["/zhiguang", "/zg-report", "/zg-continuity"],
    }
    server = {
        "serverUrl": origin + "/api/v1/mcp",
        "headers": {"Authorization": "Bearer ${STUDIO_TOKEN}"},
        "variables": [{"name": "STUDIO_TOKEN", "title": "Drama Studio API token", "link": origin + "/?view=ai"}],
    }
    return {
        "plugin.json": json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        "mcp_config.json": json.dumps({"mcpServers": {"drama_studio": server}}, indent=2) + "\n",
    }


def _installed(run) -> Path | None:
    # Even an invalid or disabled plugin can occupy the destination. agy install
    # overwrites by name, so a missing inventory entry alone cannot prove safety.
    try:
        inventory = json.loads(run("agy", "plugin", "list", "--json"))
    except ValueError:
        inventory = None
    if not isinstance(inventory, list) or any(
        not isinstance(p, dict) or not isinstance(p.get("name"), str) for p in inventory
    ):
        raise RuntimeError("Cannot read Antigravity plugin inventory. Update the agy CLI and retry.")
    matches = [p for p in inventory if p["name"] == _PLUGIN]
    dest = Path.home()
    for part in (".gemini", "config", "plugins", _PLUGIN):
        dest = dest / part
        if dest.is_symlink():
            raise RuntimeError("Cannot safely manage a linked Antigravity plugin directory.")
    if not matches and not os.path.lexists(dest):
        return None
    if len(matches) != 1 or matches[0].get("source") != "antigravity" or matches[0].get("path") != str(dest):
        raise RuntimeError("An unknown Antigravity plugin occupies drama-studio. Check /plugin before retrying.")
    return dest


def _same_copy(dest: Path, expected: Path) -> bool:
    # Never remove extra files or follow links from the installed copy.
    if dest.is_symlink() or expected.is_symlink():
        return False
    if expected.is_file():
        return (
            dest.is_file()
            and dest.stat().st_nlink == 1
            and dest.stat().st_size == expected.stat().st_size
            and dest.read_bytes() == expected.read_bytes()
        )
    if not expected.is_dir() or not dest.is_dir():
        return False
    names = {entry.name for entry in expected.iterdir()}
    return names == {entry.name for entry in dest.iterdir()} and all(
        _same_copy(dest / name, expected / name) for name in names
    )


def apply(action: str, root: Path, run) -> None:
    if action not in {"install", "update", "uninstall"}:
        raise ValueError("Unknown Antigravity plugin action")
    dest = _installed(run)
    if dest:
        if action == "install":
            raise RuntimeError("An Antigravity plugin named drama-studio is already installed.")
        if action == "update" and _same_copy(dest, root):
            return
        expected = root.parent / "previous" if action == "update" else root
        if not _same_copy(dest, expected):
            raise RuntimeError("The Antigravity plugin differs from its managed copy. Check /plugin before retrying.")
    if action == "uninstall":
        if dest:
            run("agy", "plugin", "uninstall", _PLUGIN)
            if _installed(run) is not None:
                raise RuntimeError("Antigravity still reports drama-studio as installed.")
        return

    # A local reinstall replaces the plugin in place. Do not uninstall first or
    # modify the user's separate, interactive MCP credential settings.
    run("agy", "plugin", "validate", "--strict", str(root))
    run("agy", "plugin", "install", str(root))
    installed = _installed(run)
    if not installed or not _same_copy(installed, root):
        raise RuntimeError("Cannot verify the installed Antigravity plugin. Check /plugin before retrying.")
