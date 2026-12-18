"""D05 role, isolation and revocation checks. Run with backend/.venv/bin/python scripts/pilot/permissions.py.

Use fresh generated slates and separate browser sessions. This test never targets
an existing deployment, requires no credentials and uses no recovery backup.
"""

import asyncio
import json
import os
import sys
from collections import Counter, defaultdict
from contextlib import AsyncExitStack
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile

import httpx
import pgserver
from alembic import command
from alembic.config import Config
from episode import CREW, FRAMES, ROOT, Pilot, Shot, digest, slate

MEMBERS = ("maker", "viewer", "director", "producer", "admin")
MAKE = {"producer", "maker", "admin"}
CHECK = {"producer", "director", "admin"}
SIGN = {"producer", "admin"}
VOID = {"reason": "演练结束"}
SCRIPT = {"场": "A", "镜号": "A01", "动作": "拉开舷窗", "净帧": FRAMES}


@dataclass
class Project:
    path: str
    board: str
    sid: str
    vid: str
    aid: str
    original: bytes
    release: str = ""
    manifest: str = ""
    archive: str = ""

    @property
    def shot(self):
        return f"/episodes/{self.board}/shots/{self.sid}"

    @property
    def version(self):
        return self.shot + "/versions/" + self.vid

    @property
    def receipt(self):
        return {"digest": self.manifest}

    @property
    def media(self):
        return [
            f"/boards/{self.board}",
            self.path + "/reviews?size=10",
            f"/assets/{self.aid}",
            f"/versions/{self.vid}/playback",
            f"/versions/{self.vid}/hls/master.m3u8",
            self.release,
            self.release + "/manifest.json",
            self.release + "/files/" + self.aid,
            self.release + "/package.zip",
        ]


class Matrix(Pilot):
    stage = "setup"

    async def call(self, who, path, body=None, **kwargs):
        result = await super().call(who, path, body, **kwargs)
        outcome = "rejected" if kwargs.get("deny") else "accepted"
        self.counts[self.stage][outcome] += 1
        return result

    async def row(self, p):
        (row,) = (await self.call("admin", p.path + "/reviews"))["shots"]
        return row

    async def revision(self, p):
        row = await self.row(p)
        return {"revision": row["revision"], "shot_revision": row["shot_revision"]}

    async def seed(self, path, board, number, owner):
        await self.call("admin", f"/episodes/{board}/shots?revision=1", {**SCRIPT, "场次": {"title": "甲板"}})
        (row,) = (await self.call("admin", path + "/reviews"))["shots"]
        clip = slate(self.folder / "pilot.mp4", Shot("A01", row["id"], number, ""), 1)
        await self.call(
            owner,
            f"/episodes/{board}/shots/{row['id']}/versions?revision=2&slot=video",
            files={"file": ("A01.mp4", clip)},
        )
        (row,) = (await self.call("admin", path + "/reviews"))["shots"]
        (video,) = row["videos"]
        return Project(path, board, row["id"], video["id"], video["asset"], clip)

    async def proposal(self, p):
        preview = await self.call("admin", p.path + "/releases/preview", {"board": p.board})
        assert not preview["errors"] and not preview["rows"][0]["errors"]
        return {"board": p.board, "token": preview["token"], "request_id": str(uuid4())}

    async def sign(self, p, signer):
        request = await self.proposal(p)
        if signer == "admin":
            await self.call("admin", p.path + "/releases", request, deny=422)
            request["reason"] = "隔离校验"
        issued = await self.call(signer, p.path + "/releases", request)
        assert issued["code"] == "D001"
        p.release = p.path + "/releases/" + issued["id"]
        p.manifest = issued["digest"]
        p.archive = digest(await self.call("admin", p.release + "/package.zip", raw=True))

    async def locked(self, p, who):
        manifest = await self.call(who, p.release + "/manifest.json", raw=True)
        assert digest(manifest) == p.manifest
        (row,) = json.loads(manifest)["rows"]
        assert (row["code"], row["shot_id"], row["video"]["version_id"], row["video"]["asset_id"]) == (
            "A01",
            p.sid,
            p.vid,
            p.aid,
        )
        assert await self.call(who, p.release + "/files/" + p.aid, raw=True) == p.original
        archive = await self.call(who, p.release + "/package.zip", raw=True)
        assert digest(archive) == p.archive
        with ZipFile(BytesIO(archive)) as z:
            assert z.read("manifest.json") == manifest and z.read(row["video"]["filename"]) == p.original

    async def roles(self, p):
        self.stage = "member"
        for who in MEMBERS:
            # Separate note, approval and adoption permissions. All decisions use current revisions.
            rev = await self.revision(p)
            assert await self.call(who, "/assets/" + p.aid, raw=True) == p.original
            assert (await self.call(who, "/versions/" + p.vid + "/hls/master.m3u8", raw=True)).startswith(b"#EXTM3U")
            await self.call(who, p.shot, SCRIPT, method="PUT", params=rev, deny=None if who in MAKE else 403)
            rev = await self.revision(p)
            await self.call(
                who,
                p.version + "/reviews",
                {"action": "意见", "message": who},
                params=rev,
                deny=403 if who == "viewer" else None,
            )
            await self.call(
                who, p.version + "/reviews", {"action": "通过"}, params=rev, deny=None if who in CHECK else 403
            )
            if who != "admin":
                await self.call(
                    who,
                    p.path + "/members/" + self.uid("producer"),
                    {"role": "制片", "can_sign": True},
                    method="PUT",
                    deny=403,
                )
            await self.call(who, p.path + "/activity", deny=None if who in SIGN else 403)
        for who in MEMBERS:
            await self.call(
                who,
                p.version,
                params={**await self.revision(p), "active": True},
                method="PUT",
                deny=None if who in MAKE else 403,
            )
        await self.sign(p, "producer")
        for who in MEMBERS:
            await self.locked(p, who)
            await self.call(who, p.release + "/verify", {}, deny=None if who in MAKE else 403)
            await self.call(who, p.release + "/receive", p.receipt, deny=None if who in MAKE else 403)
            if who not in SIGN:
                await self.call(who, p.path + "/releases", await self.proposal(p), deny=403)
                await self.call(who, p.release + "/void", VOID, deny=403)
        assert (await self.call("viewer", p.release))["receivers"] == 3

    async def isolated(self, p, b):
        self.stage = "cross_project"
        body = await self.proposal(b)
        for who in MEMBERS:
            if who == "admin":
                await self.locked(b, who)
                continue
            assert [v["id"] for v in await self.call(who, "/projects")] == [p.path.split("/")[-1]]
            for path in b.media:
                await self.call(who, path, deny=403)
            rev = await self.revision(b)
            await self.call(who, b.shot, SCRIPT, params=rev, method="PUT", deny=403)
            await self.call(who, b.version + "/reviews", {"action": "通过"}, params=rev, deny=403)
            await self.call(who, b.version, method="PUT", params={**rev, "active": False}, deny=403)
            await self.call(who, b.path + "/releases", body, deny=403)
            await self.call(who, b.release + "/receive", b.receipt, deny=403)
            await self.call(who, b.release + "/void", VOID, deny=403)
        # The member can read both projects, but never mix their identifiers.
        await self.call("admin", b.path + "/members/" + self.uid("editor"), {"role": "只读"}, method="PUT")
        await self.locked(b, "editor")
        await self.call("editor", b.shot, SCRIPT, method="PUT", params=await self.revision(b), deny=403)
        await self.call("editor", b.release + "/receive", b.receipt, deny=403)
        await self.call("editor", p.release + "/receive", p.receipt)
        for src, dst in ((p, b), (b, p)):
            rid = dst.release.split("/")[-1]
            await self.call("admin", src.path + "/releases/" + rid, deny=404)
            await self.call("editor", src.release + "/files/" + dst.aid, deny=404)
            await self.call("admin", src.path + "/releases/preview", {"board": src.board, "base_id": rid}, deny=404)
            await self.call(
                "admin",
                src.shot + "/versions/" + dst.vid + "/reviews",
                {"action": "通过"},
                params=await self.revision(src),
                deny=404,
            )
            focused = await self.call(
                "editor", src.path + "/reviews", params={"size": 10, "focus": dst.sid, "version": dst.vid}
            )
            assert [s["id"] for s in focused["shots"]] == [src.sid]
            assert not (await self.call("editor", src.path + "/reviews", params={"scene": "A", "board": dst.board}))[
                "shots"
            ]

    async def key(self, who, alias, scope):
        credential = await self.call(who, "@/api-keys", {"name": "授权校验", "scope": scope})
        self.clients[alias].headers["Authorization"] = "Bearer " + credential["secret"]
        return credential["id"]

    async def keys(self, p, b):
        self.stage = "credential"
        # The deliver key owner can work on both projects. Its key must stay scoped to one.
        await self.call("admin", b.path + "/members/" + self.uid("artist"), {"role": "制作"}, method="PUT")
        await self.locked(b, "artist")
        read = await self.key("producer", "reader", "read")
        clip = slate(self.folder / "pilot.mp4", Shot("A01", p.sid, 1, ""), 2)
        for who in ("reader", "ai"):
            can_write = who == "ai"
            assert (await self.call(who, "/ai/project"))["scope"] == ("deliver" if can_write else "read")
            assert (await self.call(who, "/ai/shots/" + p.sid))["code"] == "A01"
            assert await self.call(who, f"/ai/versions/{p.vid}/file", raw=True) == p.original
            await self.call(who, "/ai/shots/" + b.sid, deny=404)
            await self.call(who, f"/ai/versions/{b.vid}/file", deny=404)
            await self.call(who, "/ai/episodes/" + b.board + "/shots", deny=404)
            for project in (b, p):
                error = (404 if project == b else None) if can_write else 403
                result = await self.call(
                    who,
                    "/ai/shots/" + project.sid + "/deliveries",
                    params=await self.revision(project),
                    files={"video": ("A01.mp4", clip)},
                    headers={"Idempotency-Key": str(uuid4())},
                    deny=error,
                )
                if not error:
                    self.v2 = result["versions"][0]["id"]
                    assert result["versions"][0]["number"] == 2 and not result["versions"][0]["active"]
            # Even with a valid admin browser cookie, a Bearer request cannot use member permissions.
            auth = {"Authorization": self.clients[who].headers["Authorization"]}
            for path, data in (
                (p.version + "/reviews?revision=1", {"action": "通过"}),
                (p.path + "/releases", await self.proposal(p)),
                (p.release + "/receive", p.receipt),
                (p.release + "/void", VOID),
            ):
                await self.call("admin", path, data, headers=auth, deny=401)
            await self.call("admin", p.release + "/package.zip", headers=auth, deny=401)
        await self.call("producer", "@/api-keys/" + read, method="DELETE")
        await self.call("reader", "/ai/shots/" + p.sid, deny=401)
        await self.call("reader", f"/ai/versions/{p.vid}/file", deny=401)
        await self.call(
            "director", p.shot + "/versions/" + self.v2 + "/reviews", {"action": "通过"}, params=await self.revision(p)
        )

    async def swap(self, p, b):
        self.stage = "switches"
        for n in range(6):
            code = "A01" if n % 2 else "A12"
            target = p.vid if n % 2 else self.v2
            await self.call("maker", p.shot, {**SCRIPT, "镜号": code}, method="PUT", params=await self.revision(p))
            await self.call(
                "producer",
                p.shot + "/versions/" + target,
                method="PUT",
                params={**await self.revision(p), "active": True},
            )
            current = await self.row(p)
            assert current["code"] == code and [v["id"] for v in current["videos"] if v["active"]] == [target]
            await self.locked(p, "viewer")
            await self.locked(b, "editor")
        assert len((await self.row(b))["videos"]) == 1

    async def revoke(self, p, b):
        self.stage = "revoke"
        # Withdraw a sign grant while the browser still holds a valid preflight token.
        grant = p.path + "/members/" + self.uid("producer")
        proposed = await self.proposal(p)
        await self.call("admin", grant, {"role": "制片", "can_sign": False}, method="PUT")
        await self.call("producer", p.path + "/releases", proposed, deny=403)
        await self.call("producer", p.release + "/void", VOID, deny=403)
        await self.locked(p, "producer")
        await self.call("admin", grant, {"role": "制片", "can_sign": True}, method="PUT")
        await self.call("admin", p.path + "/members/" + self.uid("artist"), {"role": None}, method="PUT")
        for path in p.media:
            await self.call("artist", path, deny=403)
        await self.locked(b, "artist")
        await self.call("artist", p.version, method="PUT", params={**await self.revision(p), "active": False}, deny=403)
        await self.call("ai", "/ai/project", deny=401)
        await self.call(
            "ai",
            "/ai/shots/" + p.sid + "/deliveries",
            headers={"Idempotency-Key": "after-removal"},
            params=await self.revision(p),
            files={"video": ("A01.mp4", p.original)},
            deny=401,
        )
        await self.call("admin", p.path + "/members/" + self.uid("artist"), {"role": "制作"}, method="PUT")
        await self.call("ai", "/ai/project", deny=401)
        await self.locked(p, "artist")

        # A disabled producer loses both independent sessions, project keys and the release grant.
        account = self.accounts["producer"]
        credentials = {k: account[k] for k in ("username", "password")}
        await self.call("second", "/login", credentials)
        await self.key("producer", "reader", "deliver")
        await self.call("reader", "/ai/project")
        await self.locked(p, "second")
        route = "/accounts/" + account["id"]
        await self.call("admin", route, {"enabled": False}, method="PUT")
        for state in (False, True):
            if state:
                await self.call("admin", route, {"enabled": True}, method="PUT")
            for who in ("producer", "second"):
                await self.call(who, p.release + "/package.zip", deny=401)
                await self.call(who, p.path + "/releases", proposed, deny=401)
            await self.call("reader", "/ai/project", deny=401)
        await self.call("producer", "/login", credentials)
        assert not (await self.call("producer", p.path + "/releases"))["can_sign"]
        await self.call("producer", p.path + "/releases", proposed, deny=403)
        await self.call("admin", grant, {"role": "制片", "can_sign": True}, method="PUT")
        await self.call("producer", p.release + "/void", VOID)
        await self.call("admin", b.release + "/void", VOID)
        for project in (p, b):
            await self.call("admin", project.release + "/package.zip", deny=409)
            await self.call("admin", project.release + "/receive", project.receipt, deny=409)
            assert digest(await self.call("admin", project.release + "/manifest.json", raw=True)) == project.manifest
            log = await self.call("admin", project.path + "/activity")
            for action in ("签发交付", "废止交付"):
                (event,) = (e for e in log if e["action"] == action)
                assert event["actor_id"] == self.uid("producer" if project == p else "admin")
                assert event["details"]["manifest_sha256"] == project.manifest
        await self.call("admin", "/accounts/" + self.uid("maker"), {"password": token_urlsafe(24)}, method="PUT")
        await self.call("maker", "/assets/" + p.aid, deny=401)

    async def run(self):
        from app.playback import process_one

        self.counts = defaultdict(Counter)
        await self.setup()
        p = await self.seed(self.project, self.board, 1, "maker")
        other = await self.call("admin", "/projects", {"title": "另一项目", "first_episode": "不同原片"})
        b = await self.seed("/projects/" + other["id"], other["episode"], 2, "admin")
        assert p.original != b.original and p.vid != b.vid and p.sid != b.sid
        while process_one():
            pass
        await self.call("admin", b.version + "/reviews", {"action": "通过并采用"}, params=await self.revision(b))
        await self.sign(b, "admin")
        await self.roles(p)
        await self.isolated(p, b)
        await self.keys(p, b)
        await self.swap(p, b)
        await self.revoke(p, b)
        print(json.dumps({"statuses": self.stats, "stages": self.counts, "locked_download_cycles": 6}))


async def exercise(tmp):
    from app.main import app

    async with AsyncExitStack() as stack:
        clients = {}
        for name in (*CREW, "ai", "reader", "second"):
            clients[name] = await stack.enter_async_context(
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", trust_env=False)
            )
        await Matrix(clients, tmp).run()


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks.")
    sys.path.insert(0, str(ROOT / "backend"))
    for key in list(os.environ):
        if key.startswith(("STUDIO_", "OSS_", "DATABASE_", "MEDIA_", "V10_", "PG", "POSTGRES_")):
            del os.environ[key]
    with TemporaryDirectory(prefix="roles-") as directory:
        tmp = Path(directory).resolve()
        (tmp / "pg").mkdir()
        with pgserver.get_server(tmp / "pg") as pg:
            os.environ.update(
                DATABASE_URL=pg.get_uri(),
                MEDIA_DIR=str(tmp / "media"),
                STUDIO_STORAGE_CONFIG=str(tmp / "storage.json"),
                STUDIO_MCP_ROOT=str(tmp / "exchange"),
                STUDIO_V10_CONFIG=str(tmp / "v10.json"),
            )
            command.upgrade(Config(str(ROOT / "backend/alembic.ini")), "head")
            from app.db import engine

            try:
                asyncio.run(exercise(tmp))
            finally:
                engine().dispose()


if __name__ == "__main__":
    main()
