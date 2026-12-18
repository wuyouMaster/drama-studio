"""Deterministic, site-bound plugin downloads. No credentials, shell commands or local paths from requests."""

import json
import re
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from fastapi import APIRouter, HTTPException, Request, Response

from . import agent_skills
from .plugin_clients import antigravity, claude, codex

router = APIRouter(prefix="/api/v1/ai/plugins", include_in_schema=False)
VERSION = "1.0.0"
CLIENTS = {"codex": codex, "claude": claude, "antigravity": antigravity}
DIRECTORY = Path(__file__).with_name("plugin_clients")
ACTIONS = ("install", "update", "uninstall")
ARTIFACTS = ("native.zip", "manager.pyz", *(action + ".zip" for action in ACTIONS))


def site(request: Request) -> str:
    # Match the host policy of the actual MCP endpoint. Never follow forwarded
    # headers, accept a URL parameter or embed a caller-selected remote server.
    host = request.headers.get("host", "").lower()
    if request.app.state.https_host and host == request.app.state.https_host:
        return "https://" + host
    loopback = re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?", host)
    if loopback and (not loopback[1] or 0 < int(loopback[1]) <= 65535):
        return request.url.scheme + "://" + host
    raise HTTPException(400, "Use localhost or the configured STUDIO_HTTPS_HOST domain.")


def source(name: str) -> bytes:
    path = DIRECTORY / name
    if DIRECTORY.is_symlink() or path.is_symlink() or not path.is_file():
        raise HTTPException(503, "Plugin installer source unavailable")
    return path.read_bytes()


def archive(contents: dict[str, bytes]) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w") as z:
        for filename, data in sorted(contents.items()):
            info = ZipInfo(filename)
            info.create_system = 3
            info.external_attr = (0o100755 if filename.endswith(".command") else 0o100644) << 16
            z.writestr(info, data, compress_type=ZIP_DEFLATED)
    return output.getvalue()


def package(client: str, origin: str, version: str = VERSION) -> tuple[bytes, bytes]:
    adapter = CLIENTS.get(client)
    if adapter is None:
        raise HTTPException(404, "Unknown plugin client")
    items = {key: value.encode() for key, value in adapter.files(origin, version).items()}
    if client != "claude":
        prefix = adapter.SKILL_DIR.removesuffix("skills")
        items[prefix + "assets/logo.svg"] = source("logo.svg")
    for name, _, body in agent_skills.sources():
        items[f"{adapter.SKILL_DIR}/{name}/SKILL.md"] = body
    native = archive(items)
    metadata = {"client": client, "version": version, "origin": origin, "sha256": sha256(native).hexdigest()}
    manager = archive(
        {
            "__main__.py": source("manager.py"),
            "client.py": source(client + ".py"),
            "bundle.json": json.dumps(metadata, sort_keys=True).encode(),
            "native.zip": native,
        }
    )
    return native, manager


def launchers(action: str, manager: bytes) -> bytes:
    # Constant filenames and arguments. Run in isolated Python mode so local
    # modules in the Downloads folder cannot override the standard library.
    # Reject a manager accidentally replaced by unpacking another client's ZIP
    # in the same folder, even if the other manager is valid in isolation.
    check = (
        "import hashlib,pathlib,sys; "
        f"hashlib.sha256(pathlib.Path('studio-plugin.pyz').read_bytes()).hexdigest() == '{sha256(manager).hexdigest()}' "
        "or sys.exit('Wrong or damaged plugin manager. Extract this ZIP into its own directory.')"
    )
    mac = f"""#!/bin/sh
cd "$(dirname "$0")" || exit 1
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin"
python3 -I -c "{check}" && python3 -I studio-plugin.pyz {action}
result=$?
if [ -t 0 ]; then printf '\\nPress Return to close. '; read -r answer; fi
exit "$result"
"""
    windows = f"""@echo off
cd /d "%~dp0" || exit /b 1
py -3 -I -c "{check}" && py -3 -I studio-plugin.pyz {action}
set "result=%errorlevel%"
pause
exit /b %result%
"""
    return archive(
        {
            "studio-plugin.pyz": manager,
            f"{action}.command": mac.encode(),
            f"{action}.cmd": windows.replace("\n", "\r\n").encode(),
        }
    )


def artifact(filename: str, native: bytes, manager: bytes) -> bytes:
    if filename == "native.zip":
        return native
    if filename == "manager.pyz":
        return manager
    return launchers(filename.removesuffix(".zip"), manager)


@router.get("/{client}")
def manifest(client: str, request: Request):
    origin = site(request)
    native, manager = package(client, origin)
    return {
        "client": client,
        "version": VERSION,
        "origin": origin,
        "skills": len(agent_skills.NAMES),
        "sha256": {name: sha256(artifact(name, native, manager)).hexdigest() for name in ARTIFACTS},
    }


@router.get("/{client}/{filename}")
def download(client: str, filename: str, request: Request):
    if filename not in ARTIFACTS:
        raise HTTPException(404, "Unknown plugin artifact")
    data = artifact(filename, *package(client, site(request)))
    return Response(
        data,
        media_type="application/zip" if filename.endswith(".zip") else "application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="zhiguang-{client}-{VERSION}-{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
