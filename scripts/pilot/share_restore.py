"""E03. Run backend/.venv/bin/python scripts/pilot/share_restore.py.

Publish two real client invitations, dump the database, revoke one, then try
both original tokens, cookies and media URLs after a logical restore. Reuse the
same media, guest credential directory and database name on purpose. All servers,
databases, accounts, video and credentials belong to this temporary exercise.
"""

import json
import os
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pgserver
import psycopg
from episode import FRAMES, ROOT, Shot, slate

PG = Path(pgserver.__file__).parent / "pginstall" / "bin"
API = ROOT / "backend"
MEDIA = ("master.m3u8", "level-0.m3u8", "level-0.mp4", "poster", "preview.mp4")


@contextmanager
def server(folder, backup=None):
    restart = folder.exists()
    with pgserver.get_server(folder) as cluster:
        if not restart:
            with psycopg.connect(cluster.get_uri(), autocommit=True) as root:
                root.execute("CREATE ROLE pilot_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE")
                root.execute("CREATE DATABASE pilot OWNER pilot_app")
            # Exercise a hardened cluster where the database owner cannot read the control file.
            with psycopg.connect(cluster.get_uri("pilot")) as root:
                root.execute("REVOKE EXECUTE ON FUNCTION pg_catalog.pg_control_system() FROM PUBLIC")
        url = cluster.get_postmaster_info().get_uri(user="pilot_app", database="pilot")
        env = dict(os.environ, DATABASE_URL=url)
        if backup:
            subprocess.run(
                [
                    PG / "pg_restore",
                    "--single-transaction",
                    "--no-owner",
                    "--no-acl",
                    "-d",
                    url,
                    backup,
                ],
                check=True,
                timeout=90,
            )
        elif not restart:
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                cwd=API,
                env=env,
                check=True,
                timeout=90,
            )
        with psycopg.connect(url) as db:
            assert db.execute(
                "SELECT current_setting('is_superuser'), has_function_privilege('pg_control_system()', 'EXECUTE')"
            ).fetchone() == ("off", False)
            (instance,) = db.execute("SELECT id FROM share_instance").fetchone()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            origin = f"http://127.0.0.1:{sock.getsockname()[1]}/api/v1/"
            cmd = [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--fd",
                str(sock.fileno()),
                "--no-access-log",
                "--log-level",
                "warning",
            ]
            with subprocess.Popen(cmd, pass_fds=(sock.fileno(),), cwd=API, env=env) as proc:
                try:
                    with httpx.Client(base_url=origin, trust_env=False, timeout=10) as admin:
                        deadline = monotonic() + 30
                        while True:
                            if proc.poll() is not None or monotonic() > deadline:
                                raise TimeoutError("Isolated API did not start")
                            try:
                                admin.get("session").raise_for_status()
                                break
                            except httpx.ConnectError:
                                sleep(0.1)
                        yield admin, url, instance
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        proc.kill()


def post(admin, path, **body):
    return admin.post(path, json=body).raise_for_status().json()


def seed(admin, tmp, credentials):
    post(admin, "setup", **credentials, name="演练制片")
    project = post(admin, "projects", title="恢复演练", first_episode="归航")
    project_path = "projects/" + project["id"]
    shots = "episodes/" + project["episode"] + "/shots"
    post(
        admin,
        shots + "?revision=1",
        场="A",
        场次={"title": "码头"},
        镜号="A01",
        净帧=FRAMES,
        动作="离港",
    )
    (shot,) = admin.get(project_path + "/reviews").raise_for_status().json()["shots"]
    data = slate(tmp / "take.mp4", Shot("A01", shot["id"], 1, ""), 1)
    result = (
        admin.post(
            shots + "/" + shot["id"] + "/versions?revision=2&slot=video",
            files={"file": ("take.mp4", data)},
        )
        .raise_for_status()
        .json()
    )
    path = project_path + "/shares"
    deadline = monotonic() + 60
    while not admin.get(path).raise_for_status().json()["videos"][0]["ready"]:
        if monotonic() > deadline:
            raise TimeoutError("Preview rendition")
        sleep(0.2)
    return path, result["version"], shot, data


@dataclass
class Invitation:
    uid: str
    token: str
    cookie: str
    item: str

    @classmethod
    def create(cls, admin, path, version, recipient, comment=False):
        data = post(
            admin,
            path,
            kind="client",
            title="第一场",
            recipient=recipient,
            versions=[version],
            comment=comment,
        )
        url = "guest/" + data["id"]
        with httpx.Client(base_url=admin.base_url, trust_env=False) as guest:
            post(guest, url + "/open", token=data["token"])
            (item,) = guest.get(url).raise_for_status().json()["items"]
            return cls(data["id"], data["token"], guest.cookies["weave_guest"], item["id"])

    def check(self, admin, allowed):
        # Send the original cookie without re-opening the invitation first.
        url = "guest/" + self.uid
        with httpx.Client(base_url=admin.base_url, trust_env=False) as guest:
            guest.cookies.set("weave_guest", self.cookie)
            assert guest.get(url).status_code == (200 if allowed else 404)
            for route in MEDIA:
                partial = route.endswith(".mp4")
                res = guest.get(
                    url + "/items/" + self.item + "/" + route,
                    headers={"Range": "bytes=0-63"} if partial else {},
                )
                assert res.status_code == ((206 if partial else 200) if allowed else 404), (route, res.status_code)
                if allowed and partial:
                    assert len(res.content) == 64
            guest.cookies.clear()
            opened = guest.post(url + "/open", json={"token": self.token})
            assert opened.status_code == (200 if allowed else 404)


def replay(admin, path, client, shot, data):
    """Use new HTTP connections to submit identical requests after the last restore."""
    project = path.removesuffix("/shares")
    owner = admin.get("session").raise_for_status().json()["user"]["id"]
    task = post(
        admin,
        project + "/tasks",
        title="补色",
        stage="视频",
        owner_id=owner,
        shot_id=shot["id"],
        board_id=shot["board"],
    )
    package = post(
        admin, path, kind="vendor", title="补色", recipient="合成组", tasks=[{"id": task["id"], "revision": 1}]
    )
    with (
        httpx.Client(base_url=admin.base_url, trust_env=False, timeout=30) as guest,
        ThreadPoolExecutor(max_workers=8) as pool,
    ):
        guest.cookies.set("weave_guest", client.cookie)
        route = f"guest/{client.uid}/items/{client.item}/notes"
        note = {"request_id": str(uuid4()), "time_ms": 150, "message": "检查边缘"}
        receipts = list(pool.map(lambda _: post(guest, route, **note)["id"], range(8)))
        assert len(set(receipts)) == 1
        assert len(guest.get(f"guest/{client.uid}").raise_for_status().json()["notes"]) == 1
        guest.cookies.clear()
        url = "guest/" + package["id"]
        post(guest, url + "/open", token=package["token"])
        (item,) = guest.get(url).raise_for_status().json()["items"]
        body = {"note": "补色完成", "request_id": str(uuid4())}

        def submit(_):
            return (
                guest.post(url + "/items/" + item["id"] + "/deliver", data=body, files={"video": ("take.mp4", data)})
                .raise_for_status()
                .json()["number"]
            )

        assert list(pool.map(submit, range(4))) == [2] * 4
        assert len(admin.get(path).raise_for_status().json()["videos"]) == 2


def dump(url, dest):
    subprocess.run(
        [PG / "pg_dump", "-Fc", "--no-owner", "--no-acl", "-f", dest, url],
        check=True,
        timeout=90,
    )


def exercise(tmp):
    for key in list(os.environ):
        if key.startswith(("STUDIO_", "OSS_", "V10_", "PG", "POSTGRES_", "DATABASE_", "MEDIA_")):
            del os.environ[key]
    seals = tmp / "access"
    os.environ.update(
        MEDIA_DIR=str(tmp / "media"),
        STUDIO_SHARE_DIR=str(seals),
        STUDIO_STORAGE_CONFIG=str(tmp / "config.json"),
        STUDIO_MCP_ROOT=str(tmp / "mcp"),
        STUDIO_V10_CONFIG=str(tmp / "v10.json"),
    )
    backup = tmp / "before-revocation.dump"
    credentials = {"username": "pilot-admin", "password": token_urlsafe(24)}
    with server(tmp / "original") as (admin, url, first):
        path, version, shot, data = seed(admin, tmp, credentials)
        old = Invitation.create(admin, path, version, "撤销组")
        live = Invitation.create(admin, path, version, "保留组")
        old.check(admin, True)
        live.check(admin, True)
        dump(url, backup)
        post(admin, path + "/" + old.uid + "/revoke", reason="恢复演练")
        old.check(admin, False)
        live.check(admin, True)
    with server(tmp / "original") as (admin, _, same):
        assert same == first
        old.check(admin, False)
        live.check(admin, True)
    assert not (seals / old.uid).exists() and (seals / live.uid).exists()
    # Dumping the restored database again can reproduce the same catalog OIDs
    # in a third fresh cluster. Secret files for the two live grants still exist.
    grants = [old, live]
    identities = {first}
    denials = 0
    for n in (1, 2):
        with server(tmp / f"restored-{n}", backup) as (admin, url, restored):
            assert restored and restored not in identities
            identities.add(restored)
            post(admin, "login", **credentials)
            rows = admin.get(path).raise_for_status().json()["shares"]
            assert {s["id"]: s["status"] for s in rows} == {grant.uid: "invalid" for grant in grants}
            for grant in grants:
                grant.check(admin, False)
                denials += len(MEDIA) + 2
            fresh = Invitation.create(admin, path, version, "重新授权", comment=n == 2)
            fresh.check(admin, True)
            if n == 1:
                grants.append(fresh)
                backup = tmp / "second.dump"
                dump(url, backup)
            else:
                replay(admin, path, fresh, shot, data)
    print(
        json.dumps(
            {
                "non_superuser": True,
                "shared_credential_volume": True,
                "pg_control_system": False,
                "restart_preserved_grant": True,
                "logical_restores": len(identities) - 1,
                "restored_denials": denials,
                "fresh_invitation": True,
                "single_note_from_requests": 8,
                "single_take_from_requests": 4,
            }
        )
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all acceptance checks are active")
    with TemporaryDirectory(prefix="share-") as folder:
        exercise(Path(folder).resolve())
