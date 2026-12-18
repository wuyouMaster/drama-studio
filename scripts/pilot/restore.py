"""D05 sandbox restore of the synthetic episode export into a new Linux DB and filesystem.

Call with --previous PATH_TO_PREVIOUS_BACKEND_APP to verify an actual read-only application
rollback. Docker must already have postgres:17-alpine and the project's backend image.
Only the exercise's temporary containers and private network are removed on exit.
"""

import argparse
import json
import os
import secrets
import subprocess
import tarfile
from contextlib import ExitStack
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HERE = Path(__file__).resolve()
CURRENT = HERE.parents[2] / "backend" / "app"
PROBE = HERE.with_name("restore_probe.py").read_text()


def docker(*cmd, data=None, env=None, check=True):
    return subprocess.run(
        ["docker", *cmd], input=data, env=env, stdout=subprocess.PIPE, check=check, timeout=120
    ).stdout


def docker_local():
    endpoint = (
        os.getenv("DOCKER_HOST")
        or docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}").decode().strip()
    )
    if not endpoint.startswith("unix://"):
        raise SystemExit("D05 requires a local Unix socket")


def add(tar, name, content):
    info = tarfile.TarInfo(name)
    info.size = len(content)
    tar.addfile(info, BytesIO(content))


def snapshot(source):
    report = json.loads((source / "report.json").read_bytes())
    if not (
        report["accounts"]["admin"]["username"].startswith("pilot-")
        and report["media_root"] == str(source / "media")
        and len(report["releases"]) == 2
    ):
        raise SystemExit("Use a synthetic episode.py --export directory")
    files = {}
    out = BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for p in [
            source / "report.json",
            source / "studio.dump",
            source / "config" / "storage.json",
            *sorted((source / "media").rglob("*")),
        ]:
            if p.resolve() != p:
                raise ValueError("No links in the synthetic export")
            if p.is_file():
                name = str(p.relative_to(source))
                raw = p.read_bytes()
                add(tar, name, raw)
                if name.startswith(("media/", "config/")):
                    files[name] = sha256(raw).hexdigest()
        if (
            files != report["files"]
            or sha256((source / "studio.dump").read_bytes()).hexdigest() != report["dump_sha256"]
        ):
            raise ValueError("The backup changed after export")
    key = AESGCM.generate_key(bit_length=256)
    nonce = secrets.token_bytes(12)
    sealed = AESGCM(key).encrypt(nonce, out.getvalue(), b"D05")
    try:
        AESGCM(key).decrypt(nonce, sealed[:-1] + bytes([sealed[-1] ^ 1]), b"D05")
    except InvalidTag:
        pass
    else:
        raise AssertionError("Modified copy accepted")
    return key, nonce + sealed


def code(path, name):
    if path.name != "app" or not (path / "releases.py").is_file():
        raise ValueError("Expected a backend/app tree with release support")
    content = BytesIO()
    with tarfile.open(fileobj=content, mode="w") as tar:
        for pattern in ("*.py", "guide.md"):
            for p in path.glob(pattern):
                if p.resolve() != p:
                    raise ValueError("No links in application code")
                add(tar, name + "/app/" + p.name, p.read_bytes())
    return content.getvalue()


def exercise(source, previous, image, lab):
    docker_local()
    key, data = snapshot(source)
    archive = lab / "drill.aes"
    archive.write_bytes(data)
    archive.chmod(0o600)
    login = json.loads((source / "accounts.json").read_bytes())["admin"]
    login = {k: login[k] for k in ("username", "password")}
    net = "weave-drill-" + secrets.token_hex(7)
    env = {
        **os.environ,
        "POSTGRES_DB": "drill",
        "POSTGRES_HOST": "restore-db",
        "POSTGRES_USER": "drill",
        "POSTGRES_PASSWORD": secrets.token_urlsafe(28),
    }
    flags = [flag for name in ("DB", "HOST", "USER", "PASSWORD") for flag in ("--env", "POSTGRES_" + name)]
    started = monotonic()
    age = time() - (source / "studio.dump").stat().st_mtime
    with ExitStack() as stack:
        network = docker("network", "create", "--internal", net).decode().strip()
        stack.callback(docker, "network", "rm", network, check=False)

        def start(*args):
            container = (
                docker("run", "--rm", "--detach", "--pull", "never", "--network", net, *flags, *args, env=env)
                .decode()
                .strip()
            )
            stack.callback(docker, "stop", "--time", "3", container, check=False)
            return container

        db = start(
            "--network-alias", "restore-db", "--tmpfs", "/var/lib/postgresql/data:rw,size=384m", "postgres:17-alpine"
        )
        host = start(
            "--tmpfs",
            "/data:rw,size=160m,uid=10001,gid=10001",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,size=192m",
            "--env",
            "STUDIO_ISOLATED=D05",
            image,
            "sleep",
            "600",
        )

        def transfer(path, label):
            docker("exec", "-i", host, "tar", "-xf", "-", "-C", "/data", data=code(path, label))

        transfer(CURRENT, "current")
        if previous:
            transfer(previous, "previous")

        def probe(stage, data=None):
            role = "previous" if stage == "rollback" else "current"
            readonly = ["-e", "PGOPTIONS=-c default_transaction_read_only=on"] if role == "previous" else []
            return docker("exec", "-i", *readonly, "-w", "/data/" + role, host, "python", "-c", PROBE, stage, data=data)

        dump = probe("unseal", key + archive.read_bytes())
        assert sha256(dump).digest() == sha256((source / "studio.dump").read_bytes()).digest()
        for _ in range(150):
            if b"accepting connections" in docker(
                "exec", db, "pg_isready", "-h", "127.0.0.1", "-U", "drill", check=False
            ):
                break
            sleep(0.1)
        else:
            raise TimeoutError("Linux PostgreSQL")
        docker(
            "exec",
            "-i",
            db,
            "pg_restore",
            "--single-transaction",
            "--no-owner",
            "--no-privileges",
            "-U",
            "drill",
            "-d",
            "drill",
            data=dump,
        )
        print(probe("restore", json.dumps(login).encode()).decode().strip(), flush=True)
        elapsed = monotonic() - started
        if previous:
            print(probe("rollback").decode().strip(), flush=True)
        print(probe("current").decode().strip(), flush=True)
        print(
            json.dumps(
                {
                    "restored_s": round(elapsed, 2),
                    "total_s": round(monotonic() - started, 2),
                    "archive_bytes": len(data),
                    "tamper_rejected": True,
                    "snapshot_age_s": round(age, 2),
                    "rollback": bool(previous),
                    "rto_under_4h": elapsed < 14400,
                    "snapshot_under_1h": 0 <= age < 3600,
                }
            )
        )
        assert elapsed < 14400


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all acceptance checks are active")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("--previous", type=Path)
    p.add_argument("--image", default="drama-studio-backend:latest")
    args = p.parse_args()
    with TemporaryDirectory() as name:
        exercise(args.source.resolve(), args.previous.resolve() if args.previous else None, args.image, Path(name))
