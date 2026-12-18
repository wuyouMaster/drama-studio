"""Portable Python zipapp for one native client. Runs on the client computer only."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path, PurePosixPath

TOOLS = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
CONFIG = {"codex": "CODEX_HOME", "claude": "CLAUDE_CONFIG_DIR"}


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def read_bundle(path: Path):
    with zipfile.ZipFile(path) as package:
        spec = json.loads(package.read("bundle.json"))
        data = package.read("native.zip")
    if digest(data) != spec["sha256"] or spec["client"] not in TOOLS:
        raise RuntimeError("Invalid installer. Download a fresh copy from Drama Studio.")
    files = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for item in archive.infolist():
            name = item.filename
            if (
                not re.fullmatch(r"[A-Za-z0-9._/-]+", name)
                or name.startswith("/")
                or any(p in {"", ".", ".."} for p in name.split("/"))
                or name in files
                or item.file_size > 1024 * 1024
            ):
                raise RuntimeError("Invalid plugin archive.")
            files[name] = archive.read(item)
    return spec, files


def fingerprint(files):
    return {name: digest(data) for name, data in files.items()}


def validate(root: Path, record: Path, spec: dict):
    if root.is_symlink() or record.is_symlink():
        raise RuntimeError("Refusing a linked installation.")
    if not root.exists() and not record.exists():
        return None
    if not root.is_dir() or not record.is_file():
        raise RuntimeError("Unmanaged or incomplete installation. Inspect the plugin folder before retrying.")
    previous = json.loads(record.read_text(encoding="utf-8"))
    if any(previous.get(k) != spec[k] for k in ("client", "origin", "profile")):
        raise RuntimeError("Another site or client profile owns this installation. Use the original site and profile.")
    actual = {}
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise RuntimeError("Refusing a linked or special file in the installation.")
        if path.is_dir() and not any(path.iterdir()):
            raise RuntimeError("Local folders added to plugin. Move them before retrying.")
        if path.is_file():
            if path.stat().st_size > 1024 * 1024:
                raise RuntimeError("An installed file has changed. Check your local edits.")
            actual[path.relative_to(root).as_posix()] = digest(path.read_bytes())
    if not actual or actual != previous.get("files"):
        raise RuntimeError("Local plugin files have changed. Back up and reconcile your edits before retrying.")
    return previous


@contextmanager
def locked(folder):
    lock = folder / "manager.lock"
    if lock.is_symlink():
        raise RuntimeError("Invalid lock file.")
    with lock.open("a+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt

                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("Another plugin operation is already running.") from None
        yield


def runner(tool):
    executable = shutil.which(tool)
    if not executable:
        raise RuntimeError(f"Install the {tool} CLI and make it available on PATH, then retry.")
    env = dict(os.environ, NO_COLOR="1")
    env.pop("STUDIO_TOKEN", None)

    def run(program, *args):
        if program != tool or not args or args[0] not in ("plugin", "mcp"):
            raise RuntimeError("Unsupported client command.")
        with tempfile.TemporaryDirectory(prefix="zhiguang-cli-") as clean:
            try:
                result = subprocess.run(
                    [executable, *args],
                    cwd=clean,
                    env=env,
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    timeout=90,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                raise RuntimeError(f"Unable to complete the {tool} command. Check your CLI and retry.") from None
        if result.returncode:
            # Even successful inventory output may contain credentials. Never echo it.
            command = " ".join([tool, *map(str, args[:2])])
            raise RuntimeError(f"{command} failed (exit {result.returncode}). Check your CLI version and plugin list.")
        return result.stdout.decode("utf-8", errors="replace")

    return run


def version(value):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
        raise RuntimeError("Invalid plugin version.")
    return tuple(map(int, value.split(".")))


def manage(action, spec, files, adapter):
    name = spec["client"]
    home = Path.home().resolve()
    config = os.environ.get(CONFIG.get(name, ""), "")
    if config and not Path(config).is_absolute():
        raise RuntimeError(f"{CONFIG[name]} must be an absolute path.")
    if config and name == "codex" and not Path(config).is_dir():
        raise RuntimeError("CODEX_HOME does not exist. Check the selected Codex profile.")
    spec = {
        **spec,
        "profile": digest(str(Path(config).expanduser().resolve()).encode()) if config else "default",
        "files": fingerprint(files),
    }
    folder = home
    for part in (".zhiguang", "plugins", name):
        folder = folder / part
        if folder.is_symlink():
            raise RuntimeError("Refusing a linked plugin directory.")
        folder.mkdir(mode=0o700, exist_ok=True)
    root = folder / "drama-studio"
    previous = folder / "previous"
    record = folder / "receipt.json"
    print(f"Drama Studio  ·  {name}  ·  {spec['origin']}  ·  {action}")
    with locked(folder):
        if previous.exists() or previous.is_symlink():
            raise RuntimeError(f"An interrupted operation left a backup in {folder}. Check it before retrying.")
        old = validate(root, record, spec)
        if action == "status":
            print("Managed source: " + (old["version"] if old else "not installed"))
            return
        if action == "uninstall" and not old:
            print("No managed installation. Other plugins were left untouched.")
            return
        if action == "update" and not old:
            raise RuntimeError("Install this plugin first.")
        if action == "install" and old:
            if old == spec:
                print("Already installed. Use update to refresh the native client.")
                return
            raise RuntimeError("A managed version already exists. Choose update.")
        if action == "update" and version(old["version"]) > version(spec["version"]):
            raise RuntimeError("An older installer cannot downgrade this plugin.")
        run = runner(TOOLS[name])
        if action == "uninstall":
            adapter.apply(action, root, run)
            # Only remove a tree matching the stored receipt, after native removal succeeds.
            validate(root, record, spec)
            shutil.rmtree(root)
            record.unlink()
            print("Plugin removed. Project files and server keys are unchanged.")
            return
        with tempfile.TemporaryDirectory(prefix="stage-", dir=folder) as tmp:
            stage = Path(tmp) / "source"
            for filename, body in files.items():
                destination = stage / PurePosixPath(filename)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(body)
            receipt = Path(tmp) / "receipt.json"
            receipt.write_text(json.dumps(spec, sort_keys=True), encoding="utf-8")
            if old:
                root.rename(previous)
            registered = False
            try:
                stage.rename(root)
                adapter.apply(action, root, run)
                registered = True
                receipt.replace(record)
            except BaseException:
                if registered and not old:
                    # Undo only an installation that this invocation completed.
                    # A failed preflight might instead indicate somebody else's plugin.
                    adapter.apply("uninstall", root, run)
                if root.exists() and not stage.exists():
                    root.rename(stage)
                if old:
                    previous.rename(root)
                    # Let a client that partially refreshed its cache reload the last known version.
                    stage.rename(previous)
                    try:
                        adapter.apply("update" if name == "antigravity" else "install", root, run)
                    except (RuntimeError, OSError, ValueError, KeyError):
                        print(
                            "Original source restored. Check the native plugin list before retrying.", file=sys.stderr
                        )
                    finally:
                        previous.rename(stage)
                raise
            if old:
                shutil.rmtree(previous)
    print(f"Installed drama-studio {spec['version']}. Restart the client or reload its plugins.")
    if name == "antigravity":
        print("Set STUDIO_TOKEN in plugin settings and enable the plugin.")
    else:
        print("Set STUDIO_TOKEN in the client environment. Do not put it in chat or in the plugin.")


def main():
    if sys.version_info < (3, 9):  # noqa: UP036 - standalone client, independent of backend Python
        sys.exit("Drama Studio requires Python 3.9 or newer.")
    import client

    parser = argparse.ArgumentParser(description="Manage Drama Studio in your local AI client")
    parser.add_argument("action", choices=("install", "update", "uninstall", "status"))
    args = parser.parse_args()
    os.umask(0o077)
    try:
        spec, files = read_bundle(Path(sys.argv[0]))
        manage(args.action, spec, files, client)
    except RuntimeError as exc:
        print("Drama Studio:", exc, file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        print("Check the installer, profile, directory permissions and local receipt.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
