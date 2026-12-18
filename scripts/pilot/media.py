"""D03. From the repo root run backend/.venv/bin/python scripts/pilot/media.py [all|large|play|limit].

Requires frontend dependencies and Playwright Chromium for play. Uses a private
loopback listener, temporary PostgreSQL and locally generated video only.
Allow about 3 GiB free disk and four minutes. Logs are aggregate metrics only.
Cold playback starts in a new browser context, warm playback reuses that page.
The optional limit run needs 8 GiB free to test 1 GiB delivery plus API restart.
Both measure HLS source selection through the first decoded 720p frame.
"""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4
from zipfile import ZipFile

import httpx
import pgserver
from imageio_ffmpeg import get_ffmpeg_exe

ROOT = Path(__file__).resolve().parents[2]
MIB = 1024**2
PART = 4 * MIB
TRANSFERS = "storage/transfers"


def result(**metrics):
    print(json.dumps(metrics, ensure_ascii=False), flush=True)


def ok(response):
    if not response.is_success:
        raise AssertionError(f"{response.request.url.path} -> {response.status_code} {response.text[:160]}")
    return response.json()


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def video(path, seconds, large=False, limit=False):
    args = ["-crf", "14", "-g", "1", "-fs", str((1020 if limit else 256) * MIB)] if large else ["-crf", "16"]
    size = "1920x1080" if large else "1280x720"
    subprocess.run(
        [
            get_ffmpeg_exe(),
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={size}:rate=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=330",
            "-t",
            str(seconds),
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            *args,
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )
    if limit:
        # FFmpeg stops on a packet boundary. Round up to exactly 1 GiB with a legal MP4 free box.
        gap = 1024 * MIB - path.stat().st_size
        assert 8 <= gap < 6 * MIB, gap
        with path.open("ab") as f:
            f.write(gap.to_bytes(4, "big") + b"free" + bytes(gap - 8))
        result(mp4_padding_bytes=gap)
    return path


@contextmanager
def studio(tmp, limit=False):
    space = 8 if limit else 3
    if shutil.disk_usage(tmp).free < space * 1024**3:
        raise RuntimeError(f"D03 requires {space} GiB free temporary disk space")
    database = tmp / "db"
    database.mkdir()
    with pgserver.get_server(database) as cluster, socket.socket() as sock:
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("STUDIO_", "POSTGRES_", "DATABASE_", "OSS_", "V10_"))
        }
        env.update(
            TMPDIR=str(tmp),
            DATABASE_URL=cluster.get_uri(),
            MEDIA_DIR=str(tmp / "media"),
            STUDIO_STORAGE_CONFIG=str(tmp / "storage.json"),
            STUDIO_MCP_ROOT=str(tmp / "exchange"),
            STUDIO_V10_CONFIG=str(tmp / "empty.json"),
            STUDIO_SETUP_TOKEN=secrets.token_hex(32),
        )
        cwd = ROOT / "backend"
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=cwd,
            env=env,
            check=True,
        )
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}/api/v1/"

        # Inherit the socket so no other process can claim the port between checks.
        def launch():
            return subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--fd",
                    str(sock.fileno()),
                    "--no-access-log",
                    "--no-proxy-headers",
                    "--log-level",
                    "warning",
                ],
                cwd=cwd,
                env=env,
                pass_fds=[sock.fileno()],
            )

        proc = launch()

        def restart():
            nonlocal proc
            proc.kill()
            proc.wait(timeout=10)
            proc = launch()
            # The API inherits the listening socket and reuses the same DB and volume.
            assert ok(admin.get("session"))["user"]["username"] == "d03"

        try:
            with httpx.Client(base_url=base, trust_env=False, timeout=60) as admin:
                for _ in range(150):
                    if proc.poll() is not None:
                        raise RuntimeError("Temporary server failed to start")
                    try:
                        if ok(admin.get("session"))["setup"]:
                            break
                    except httpx.ConnectError:
                        sleep(0.1)
                else:
                    raise RuntimeError("No fresh studio")
                ok(
                    admin.post(
                        "setup",
                        json={
                            "username": "d03",
                            "name": "D03",
                            "password": secrets.token_hex(20),
                            "setup_token": env["STUDIO_SETUP_TOKEN"],
                        },
                    )
                )
                yield admin, restart
        finally:
            proc.terminate()
            proc.wait(timeout=30)


def prepare(admin, shots):
    episode = ok(admin.post("projects", json={"title": "D03", "first_episode": "媒体验收"}))
    board = episode["episode"]
    for index in range(shots):
        ok(
            admin.post(
                f"episodes/{board}/shots?revision={index + 1}",
                json={
                    "镜号": f"M{index + 1:02}",
                    "场": "S",
                    "场次": {"title": "摄影棚"} if index == 0 else None,
                    "动作": "测试",
                    "净帧": 144,
                },
            )
        )
    rows = ok(admin.get(f"boards/{board}"))["rows"]
    return (
        episode["id"],
        board,
        [f"episodes/{board}/shots/{r['id']}/versions" for r in rows],
    )


def spec(path):
    with path.open("rb") as f:
        parts = [hashlib.md5(b, usedforsecurity=False).hexdigest() for b in iter(lambda: f.read(PART), b"")]
    return {
        "file": {"name": path.name, "slot": "video", "size": path.stat().st_size},
        "md5": parts,
    }


class Unplugged(Exception):
    """Raise in the streaming request body, forcing httpx to close its TCP connection."""


def interrupt(admin, route, content):
    def broken():
        yield b'--test\r\nContent-Disposition: form-data; name="file"; filename="part"\r\n\r\n'
        yield content[: PART // 2]
        raise Unplugged

    try:
        admin.post(
            route,
            content=broken(),
            headers={"Content-Type": "multipart/form-data; boundary=test"},
        )
    except Unplugged:
        return
    raise AssertionError("Upload was not interrupted")


def resume(admin, route, path):
    with path.open("wb") as output:
        with admin.stream("GET", route) as response:
            response.raise_for_status()
            tag = response.headers["etag"]
            size = int(response.headers["content-length"])
            for data in response.iter_bytes(chunk_size=MIB):
                output.write(data)
                if output.tell() >= 17 * MIB:
                    break
        pos = output.tell()
        assert 0 < pos < size
        headers = {"Range": f"bytes={pos}-", "If-Range": tag}
        with admin.stream("GET", route, headers=headers) as response:
            assert response.status_code == 206, (
                route.split("/")[-1],
                response.status_code,
            )
            assert response.headers["content-range"] == f"bytes {pos}-{size - 1}/{size}"
            assert response.headers["etag"] == tag
            for data in response.iter_bytes():
                output.write(data)
        assert output.tell() == size
    assert tag.strip('"') == sha(path)
    result(download=path.suffix, resumed_from=pos, status=206, bytes=size)


def large(admin, tmp, restart=None):
    project, board, (versions,) = prepare(admin, 1)
    clip = video(tmp / "camera.mp4", 360 if restart else 160, large=True, limit=bool(restart))
    checksum = sha(clip)
    plan = {"project": project, **spec(clip)}
    if restart:
        assert plan["file"]["size"] == 1024 * MIB and len(plan["md5"]) == 256
        over = {**plan, "file": {**plan["file"], "size": 1024 * MIB + 1}}
        denied = admin.post(TRANSFERS, json=over)
        assert denied.status_code == 422 and denied.json()["detail"][0]["loc"][-1] == "size"
        result(over_limit_bytes=1, status=denied.status_code)
    assert plan["file"]["size"] >= 255 * MIB
    cut = 193 if restart else 10
    started = monotonic()
    initial = ok(admin.post(TRANSFERS, json=plan))
    task = f"{TRANSFERS}/{initial['id']}"
    count = len(plan["md5"])
    with clip.open("rb") as source:
        for n in range(1, count + 1):
            body = source.read(PART)
            route = f"{task}/parts/{n}"
            if n == cut:
                interrupt(admin, route, body)
                assert admin.post(task + "/complete").status_code == 409
                if restart:
                    restart()
                progress = ok(admin.post(TRANSFERS, json=plan))
                assert progress["id"] == initial["id"]
                assert [part["number"] for part in progress["missing"]] == list(range(n, count + 1))
            assert ok(admin.post(route, files={"file": ("part", body)}))["number"] == n
    ticket = ok(admin.post(task + "/complete"))
    assert ok(admin.post(task + "/complete")) == ticket
    data = {"staged": json.dumps([ticket["ticket"]])}
    commit = versions + "?revision=2&slot=video&shot_revision=1"
    created = ok(admin.post(commit, data=data))
    assert admin.post(commit, data=data).status_code == 409
    assert created["number"] == 1
    result(
        upload_bytes=plan["file"]["size"],
        parts=count,
        skipped=cut - 1,
        cut_midway=cut,
        restarted=bool(restart),
        elapsed_s=round(monotonic() - started, 3),
        sha256=checksum,
    )
    ok(
        admin.post(
            versions + f"/{created['version']}/reviews?revision=3",
            json={"action": "通过并采用"},
        )
    )
    releases = f"projects/{project}/releases"
    scope = {"board": board}
    preview = ok(admin.post(releases + "/preview", json=scope))
    assert preview["rows"][0]["errors"] == []
    entry = preview["rows"][0]["video"]
    assert entry["sha256"] == checksum
    release = ok(
        admin.post(
            releases,
            json={
                **scope,
                "token": preview["token"],
                "request_id": str(uuid4()),
                "reason": "D03",
            },
        )
    )
    base = releases + "/" + release["id"]
    output = tmp / "saved.mp4"
    resume(admin, base + "/files/" + entry["asset_id"], output)
    assert sha(output) == checksum
    output.unlink()
    archive = tmp / "delivery.zip"
    resume(admin, base + "/package.zip", archive)
    with ZipFile(archive) as package:
        assert hashlib.sha256(package.read("manifest.json")).hexdigest() == release["digest"]
        with package.open(entry["filename"]) as source:
            assert hashlib.file_digest(source, "sha256").hexdigest() == checksum
    receipt = ok(admin.post(base + "/receive", json={"digest": release["digest"]}))
    assert receipt["received"] and receipt["receivers"] == 1
    items = ok(admin.get(f"boards/{board}"))["rows"][0]["versions"]
    assert len(items) == 1 and items[0]["active"] and items[0]["id"] == created["version"]
    # Both successful and interrupted responses must release their temporary copy.
    assert not list(tmp.glob("studio-release-*"))
    result(delivered=1, sha256_verified=True, active_versions=1, receipt=True, leaked_downloads=0)


def account(admin, project, number, role):
    credentials = {"username": f"pilot-{number:02}", "password": secrets.token_hex(18)}
    uid = ok(admin.post("accounts", json={**credentials, "name": f"D03-{number:02}"}))["id"]
    ok(admin.put(f"projects/{project}/members/{uid}", json={"role": role}))
    with httpx.Client(base_url=admin.base_url, trust_env=False) as session:
        ok(session.post("login", json=credentials))
        ok(session.post("password", json={"previous": credentials["password"], "password": secrets.token_hex(18)}))
        return session.cookies["studio_session"]


def play(admin, tmp):
    project, board, routes = prepare(admin, 5)
    clips = []
    # Review and adopt V1 before other users sign in. Play the first two
    # approved videos while all five shots receive fresh candidates.
    sources = {n: video(tmp / f"take-{n}.mp4", n) for n in (6, 30)}
    for index, route in enumerate(routes):
        seconds = 30 if index == 1 else 6
        path = sources[seconds]
        with path.open("rb") as source:
            created = ok(
                admin.post(route + "?revision=6&shot_revision=1&slot=video", files={"file": (path.name, source)})
            )
        vid = created["version"]
        ok(admin.post(f"{route}/{vid}/reviews?revision={created['revision']}", json={"action": "通过并采用"}))
        if index < 2:
            clips.append({"seconds": seconds, "version": vid, "path": str(path)})
    cookies = [account(admin, project, idx, "只读" if idx < 10 else "制作") for idx in range(15)]
    for clip in clips:
        for _ in range(240):
            playback = ok(admin.get(f"versions/{clip['version']}/playback"))
            if any(r.get("height") == 720 and r.get("bandwidth") for r in playback["renditions"]):
                break
            assert playback["processing"] in ("排队中", "转码中"), playback["processing"]
            sleep(1)
        else:
            raise AssertionError("No 720p rendition")
    original = ok(admin.get(f"boards/{board}"))
    adopted = [row["versions"][0]["id"] for row in original["rows"]]
    assert all(row["versions"][0]["active"] for row in original["rows"])
    rounds = 2
    data = {
        "base": str(admin.base_url),
        "probe": original["rows"][0]["versions"][0]["asset"],
        "cookies": cookies,
        "clips": clips,
        "rounds": rounds,
        "revision": original["revision"],
        "routes": routes,
    }
    subprocess.run(
        ["node", str(Path(__file__).with_suffix(".mjs"))],
        input=json.dumps(data),
        text=True,
        cwd=ROOT / "frontend",
        timeout=420,
        check=True,
    )
    # Read each independent uploader's originals back from the authenticated HTTP endpoint.
    digests = {c["seconds"]: sha(Path(c["path"])) for c in clips}
    rows = ok(admin.get(f"boards/{board}"))["rows"]
    count = size = 0
    expected = [c["seconds"] for c in clips for _ in range(2 * rounds)]
    for row, prior in zip(rows, adopted, strict=True):
        assert [v["id"] for v in row["versions"] if v["active"]] == [prior]
        items = sorted(row["versions"], key=lambda v: v["number"])
        assert [v["number"] for v in items] == list(range(1, len(expected) + 2))
        for v, seconds in zip(items[1:], expected, strict=True):
            assert not v["active"] and v["review"] == "待审核"
            with admin.stream("GET", "assets/" + v["asset"]) as response:
                response.raise_for_status()
                checksum = hashlib.sha256()
                for chunk in response.iter_bytes():
                    checksum.update(chunk)
                    size += len(chunk)
            assert checksum.hexdigest() == digests[seconds]
            count += 1
    result(uploaded_versions=count, uploaded_bytes=size, prior_adoptions_kept=len(adopted), sha256_verified=count)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all acceptance checks are active")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["large", "play", "all", "limit"], default="all", nargs="?")
    args = parser.parse_args()
    for run in ["large", "play"] if args.mode == "all" else [args.mode]:
        with (
            TemporaryDirectory(prefix="pilot-media-") as folder,
            studio(Path(folder), run == "limit") as (client, reboot),
        ):
            if run in ("large", "limit"):
                large(client, Path(folder), reboot if run == "limit" else None)
            else:
                play(client, Path(folder))
