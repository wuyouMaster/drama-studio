"""D01/D02. Real HTTP and PostgreSQL, no configurable target or persistent data."""

import argparse
import asyncio
import json
import math
import os
import random
import shutil
import socket
import subprocess
import sys
import time
from collections import Counter, defaultdict
from contextlib import AsyncExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
import pgserver
from sqlalchemy import create_engine, insert, text
from sqlalchemy.orm import Session

BACKEND = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND))
from app.access import COOKIE, digest
from app.models import (
    Account,
    Asset,
    Board,
    Episode,
    Login,
    MediaVersion,
    Member,
    Project,
    ReviewEvent,
    Scene,
    Shot,
    Task,
)

PROJECT = "projects/capacity"
CLIENTS = 20
MOVIE = BACKEND / "app" / "tideline" / "train.mp4"


def log(**fields):
    print(json.dumps(fields, ensure_ascii=False), flush=True)


def card(n, action="开门"):
    return {
        "镜号": f"C{n:04}",
        "净帧": 120,
        "场": f"S{n // 25}",
        "动作": action,
        "台词": "到了吗",
        "核对": "注意视线",
    }


def populate(engine, media):
    # Use real media and separate versions. No transcodes in the API capacity run.
    tokens = [uuid4().hex for _ in range(CLIENTS)]
    ids = [uuid4() for _ in tokens]
    base = media.resolve() / "one"
    base.mkdir(parents=True)
    shutil.copyfile(MOVIE, base / MOVIE.name)
    with Session(engine) as db:
        db.add(Project(id="capacity", title="容量演练"))
        db.execute(
            insert(Account),
            [
                {
                    "id": uid,
                    "username": f"local-{n}",
                    "name": f"成员 {n}",
                    "secret": "disabled",
                    "temporary": False,
                }
                for n, uid in enumerate(ids)
            ],
        )
        db.flush()
        db.add(
            Board(
                id="one",
                project_id="capacity",
                subtitle="第一集",
                root=str(base),
                settings={"fps": 24, "documents": []},
            )
        )
        db.flush()
        db.add(Episode(board_id="one", project_id="capacity", number=1))
        db.execute(
            insert(Member),
            [
                {
                    "project_id": "capacity",
                    "account_id": uid,
                    "role": "制片" if n < 12 else "制作" if n < 17 else "审核" if n < 19 else "只读",
                }
                for n, uid in enumerate(ids)
            ],
        )
        db.execute(
            insert(Login),
            [
                {
                    "account_id": uid,
                    "digest": digest(token),
                    "expires": datetime.now(UTC) + timedelta(hours=2),
                }
                for uid, token in zip(ids, tokens)
            ],
        )
        db.execute(
            insert(Scene),
            [{"board_id": "one", "position": n, "code": f"S{n}", "info": {"title": f"场景{n}"}} for n in range(40)],
        )
        shots = []
        videos = []
        notes = []
        assets = []
        tasks = []
        for n in range(1000):
            sid = uuid4()
            shots.append(
                {
                    "id": sid,
                    "board_id": "one",
                    "code": card(n)["镜号"],
                    "info": card(n),
                    "position": n,
                }
            )
            if n % 5 == 0:
                tasks.append(
                    {
                        "id": uuid4(),
                        "shot_id": sid,
                        "board_id": "one",
                        "project_id": "capacity",
                        "title": "校对",
                        "stage": "合成",
                        "details": "",
                        "priority": "普通",
                        "owner_id": ids[n % 5 + 12],
                    }
                )
            for j in range(1, 6):
                vid, aid = uuid4(), uuid4()
                assets.append(
                    {
                        "id": aid,
                        "board_id": "one",
                        "path": MOVIE.name,
                        "byte_size": MOVIE.stat().st_size,
                    }
                )
                videos.append(
                    {
                        "id": vid,
                        "shot_id": sid,
                        "slot": "video",
                        "number": j,
                        "asset_id": aid,
                        "name": f"take-{n}-{j}.mp4",
                        "note": "交片",
                        "review": "已通过" if j < 5 else "待审核",
                        "active": j == 4,
                        "duration_ms": 5000,
                        "processing": "已就绪",
                        "uploader_id": ids[12 + n % 5],
                    }
                )
                for k in range(2):
                    notes.append(
                        {
                            "version_id": vid,
                            "action": "意见",
                            "category": "画面",
                            "message": f"检查车窗倒影 {n}/{j}/{k}",
                            "time_ms": k * 700,
                            "owner": "",
                            "priority": "普通",
                            "actor_id": ids[17 + k],
                            "reviewer": "导演",
                        }
                    )
        db.flush()
        for table, rows in (
            (Shot, shots),
            (Task, tasks),
            (Asset, assets),
            (MediaVersion, videos),
            (ReviewEvent, notes),
        ):
            db.execute(insert(table), rows)
        db.execute(text("ANALYZE"))
        db.commit()
    return tokens, [(s["id"], v["id"]) for s, v in zip(shots, videos[4::5])]


def decision(row):
    return f"episodes/one/shots/{row[0]}/versions/{row[1]}/reviews?revision=1&shot_revision=1"


def note():
    return {
        "action": "意见",
        "message": "复核视线连续性",
        "time_ms": 1200,
        "request_id": str(uuid4()),
    }


def metrics(times):
    values = sorted(times)
    return (
        {
            "n": len(values),
            **{f"p{p}": round(values[math.ceil(len(values) * p / 100) - 1], 1) for p in (50, 95, 99, 100)},
        }
        if times
        else {}
    )


async def baseline(client):
    for paged in (False, True):
        for _ in range(3):
            start = time.monotonic()
            response = (await client.get(PROJECT + "/reviews", params={"size": 20} if paged else {})).raise_for_status()
            elapsed = round((time.monotonic() - start) * 1000, 1)
            data = response.json()
            log(
                paged=paged,
                ms=elapsed,
                bytes=len(response.content),
                shots=len(data["shots"]),
                videos=sum(len(s["videos"]) for s in data["shots"]),
            )


async def capacity(crew, rows, engine, seconds):
    timing = defaultdict(list)
    codes = Counter()
    faults = []
    actions = [
        "review",
        "tasks",
        "desk",
        "brief",
        "home",
        "review",
        "note",
        "review",
        "brief",
        "note",
        "search",
        "edit",
        "conflict",
        "reject",
        "notices",
    ]

    revisions = [1] * len(rows)

    async def request(c, i, action, cycle, record):
        n = (i + cycle * CLIENTS) % 1000
        shot = rows[n]
        params = {"size": 20, "page": (cycle * 3 + i) % 100}
        expected = 200
        if action == "search":
            params.update(q=f"C0{n // 100}", page=0)
        if action in {"note", "reject", "conflict"}:
            payload = note()
            url = decision(shot)
            if action == "reject":
                expected = 403
                c = crew[-1]
            elif action == "conflict":
                c = crew[i % 12]
                expected = 409
                url = url.replace("shot_revision=1", "shot_revision=0")
                payload = {"action": "通过"}
            elif i == 19:
                c = crew[0]
            method = "POST"
            options = {"json": payload}
        elif action == "edit":
            if i >= 17:
                c = crew[1]
            url = f"episodes/one/shots/{shot[0]}?revision=1&shot_revision={revisions[n]}"
            options = {"json": card(n, f"开门 {cycle}")}
            method = "PUT"
        else:
            method = "GET"
            url = {
                "review": PROJECT + "/reviews",
                "search": PROJECT + "/reviews",
                "tasks": PROJECT + "/tasks",
                "desk": "desk?project=capacity",
                "brief": PROJECT + f"/shots/{shot[0]}/brief",
                "home": "projects",
                "notices": "notices",
            }[action]
            options = {"params": params} if action in {"review", "search"} else {}
        start = time.monotonic()
        try:
            res = await c.request(method, url, **options)
            elapsed = (time.monotonic() - start) * 1000
            status = res.status_code
            if status == 200 and action == "edit":
                revisions[n] = res.json()["shot_revision"]
            if status == expected and action in ("review", "search"):
                result = res.json()
                if len(result["entries"]) != 20 or result["counts"]["all"] != (500 if action == "search" else 5000):
                    status = "bad-page"
        except httpx.HTTPError as error:
            status = type(error).__name__
        if not record:
            assert status == expected, (action, status)
            return
        codes[str(status)] += 1
        if status != expected:
            if len(faults) < 10:
                faults.append((action, status))
            codes["unexpected"] += 1
        elif status == 200:
            timing[action].append(elapsed)
            timing["write" if method != "GET" else "list" if action != "brief" else "detail"].append(elapsed)

    for j, action in enumerate(actions):
        await request(crew[j], j, action, 0, False)

    def count():
        with engine.connect() as conn:
            return conn.scalar(text("select count(*) from review_events"))

    initial = count()
    start = time.monotonic()
    log(
        warmed=True,
        started=datetime.now(UTC).isoformat(),
        duration=seconds,
        connections=CLIENTS,
        initial_notes=initial,
    )

    async def session(i, c):
        rng = random.Random(501 + i)
        await asyncio.sleep(i / 10)
        cycle = 0
        while time.monotonic() - start < seconds:
            await request(c, i, actions[(i + cycle) % len(actions)], cycle, True)
            cycle += 1
            await asyncio.sleep(min(max(0, seconds - (time.monotonic() - start)), rng.uniform(1.5, 3.5)))

    async def report():
        for _ in range(seconds // 60):
            await asyncio.sleep(60)
            log(
                seconds=round(time.monotonic() - start),
                codes=codes,
                list_ms=metrics(timing["list"]),
                write_ms=metrics(timing["write"]),
                faults=faults,
            )

    monitor = asyncio.create_task(report())
    await asyncio.gather(*(session(i, c) for i, c in enumerate(crew)))
    monitor.cancel()
    actual = count() - initial
    log(
        done=True,
        seconds=round(time.monotonic() - start, 2),
        ms={k: metrics(v) for k, v in timing.items()},
        codes=codes,
        added_notes=actual,
        faults=faults,
    )
    assert len(timing["note"]) == actual
    assert metrics(timing["list"])["p95"] <= 800 and metrics(timing["write"])["p95"] <= 1000 and not faults


async def burst(clients):
    async def one(client, page):
        start = time.monotonic()
        response = (await client.get(PROJECT + "/reviews", params={"size": 20, "page": page})).raise_for_status()
        elapsed = (time.monotonic() - start) * 1000
        result = response.json()
        assert result["page"] == page and len(result["entries"]) == 20 and result["counts"]["all"] == 5000
        return elapsed

    samples = []
    for wave in range(10):
        samples.extend(await asyncio.gather(*(one(c, n + wave * 20) for n, c in enumerate(clients))))
    log(burst_ms=metrics(samples), waves=10)


@contextmanager
def serve(env):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        cmd = [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--fd",
            str(sock.fileno()),
            "--lifespan",
            "off",
            "--no-access-log",
            "--log-level",
            "warning",
        ]
        process = subprocess.Popen(cmd, cwd=BACKEND, env=env, pass_fds=(sock.fileno(),))
    try:
        yield port
    finally:
        process.terminate()
        process.wait(timeout=20)


async def run(root, pg, mode, seconds, servers):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            (
                "STUDIO_",
                "V10_",
                "POSTGRES_",
                "PG",
                "OSS_",
                "TEST_",
                "DATABASE_",
                "MEDIA_DIR",
            )
        )
    }
    media = root / "media"
    env.update(
        DATABASE_URL=pg.get_uri(),
        MEDIA_DIR=str(media),
        STUDIO_MCP_ROOT=str(root / "mcp"),
        STUDIO_STORAGE_CONFIG=str(root / "storage.json"),
        STUDIO_V10_CONFIG=str(root / "v10.json"),
    )
    await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        check=True,
    )
    engine = create_engine(pg.get_uri().replace("postgresql://", "postgresql+psycopg://", 1))
    try:
        tokens, rows = populate(engine, media)
        async with AsyncExitStack() as stack:
            ports = [stack.enter_context(serve(env)) for _ in range(servers)]
            log(api_processes=servers, mode=mode, db=engine.dialect.name, sessions=len(tokens))
            clients = [
                await stack.enter_async_context(
                    httpx.AsyncClient(
                        base_url=f"http://127.0.0.1:{ports[i % servers]}/api/v1/",
                        cookies={COOKIE: t},
                        timeout=30,
                        trust_env=False,
                    )
                )
                for i, t in enumerate(tokens)
            ]
            for i in range(servers):
                for _ in range(180):
                    try:
                        r = await clients[i].get("session")
                        assert r.raise_for_status().json()["user"]["username"] == f"local-{i}"
                        break
                    except httpx.ConnectError:
                        await asyncio.sleep(0.1)
                else:
                    raise TimeoutError("test server")
            if mode == "baseline":
                await baseline(clients[0])
                await burst(clients)
            elif mode == "browser":
                sid, vid = rows[-1]
                await asyncio.to_thread(
                    subprocess.run,
                    ["node", str(Path(__file__).with_name("queue.mjs").resolve())],
                    cwd=BACKEND.parent / "frontend",
                    env=env,
                    input=json.dumps(
                        {
                            "token": tokens[0],
                            "port": ports[0],
                            "sid": str(sid),
                            "vid": str(vid),
                            "outDir": str(root.resolve() / "dist"),
                        }
                    ),
                    text=True,
                    check=True,
                    timeout=100,
                )
            elif mode == "race":
                from races import exercise

                await exercise(clients, rows, engine)
            else:
                await capacity(clients, rows, engine, seconds)
    finally:
        engine.dispose()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all acceptance checks are active")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["baseline", "race", "capacity", "browser"])
    parser.add_argument("--seconds", type=int, default=1800, choices=range(10, 3601), metavar="10..3600")
    parser.add_argument(
        "--servers",
        type=int,
        choices=[1, 2],
        default=1,
        help="Independent API instances sharing the same database and media",
    )
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "pg").mkdir()
        with pgserver.get_server(root / "pg") as pg:
            asyncio.run(run(root, pg, args.mode, args.seconds, args.servers))
