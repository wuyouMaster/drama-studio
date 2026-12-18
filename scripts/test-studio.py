"""Run browser writes against an isolated Postgres cluster and a temporary media directory."""

import os
import secrets
import struct
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from urllib.request import urlopen

import av
import httpx
import pgserver
from imageio_ffmpeg import get_ffmpeg_exe

root = Path(__file__).resolve().parents[1]
(root / ".local").mkdir(exist_ok=True)
with TemporaryDirectory(dir=root / ".local") as working:
    path = Path(working)
    clip = path / "take.webm"
    with av.open(str(clip), "w", format="webm") as out:
        codec = out.add_stream("libvpx", rate=24)
        codec.cctx.width, codec.cctx.height, codec.cctx.pix_fmt = 64, 48, "yuv420p"
        for i in range(24):
            frame = av.VideoFrame(64, 48, "yuv420p")
            for plane in frame.planes:
                plane.update(bytes([96 + i]) * plane.buffer_size)
            out.mux(codec.encode(frame))
        out.mux(codec.encode(None))
    large = path / "rain.mp4"
    subprocess.run([get_ffmpeg_exe(),"-loglevel","error","-f","lavfi","-i","testsrc2=size=960x540:rate=24",
                    "-f","lavfi","-i","sine=frequency=330","-t","6","-c:v","libx264","-threads","2","-preset","veryfast",
                    "-pix_fmt","yuv420p","-c:a","aac",str(large)],check=True)
    # Valid ISO BMFF free space forces a third chunk without a long encode.
    with large.open("ab") as pad:
        pad.write(struct.pack(">I4s", 8388616, b"free"))
        pad.write(bytes(8388608))
    dbpath = path / "db"
    dbpath.mkdir()
    with pgserver.get_server(dbpath) as pg:
        env = {
            **os.environ,
            "DATABASE_URL": pg.get_uri(),
            "MEDIA_DIR": str(path / "media"),
            "STUDIO_MCP_ROOT": str(path / "mcp"),
            "STUDIO_SHARE_DIR": str(path / "access"),
            "STUDIO_EXTERNAL_SHARING": "1",
            "STUDIO_STORAGE_CONFIG": str(path / "storage.json"),
            "WEB_URL": "http://127.0.0.1:5196/",
            "V10_ROOT": os.getenv("V10_ROOT", str(path / "empty")),
            "API_ORIGIN": "http://127.0.0.1:8112",
            "STUDIO_GENERATOR_MODE": "local", "STUDIO_GENERATOR_PAID": "0",
            "STUDIO_GENERATOR_DRAFT_COST": "500", "STUDIO_GENERATOR_FINAL_COST": "1000",
            "STUDIO_ISOLATED": "yes",
            "TEST_VIDEO": str(clip),
            "TEST_LARGE": str(large),
        }
        for variable in (
            "STUDIO_SETUP_TOKEN", "STUDIO_HTTPS_HOST", "STUDIO_STDIO_LAUNCHER", "TEST_SETUP_TOKEN",
            "STUDIO_GENERATOR_KEY", "STUDIO_GENERATOR_URL", "STUDIO_GENERATOR_CALLBACK_BASE",
            "OSS_ACCESS_KEY_ID", "OSS_ACCESS_KEY_SECRET", "STUDIO_CDN_KEY",
        ):
            env.pop(variable, None)
        caddy = os.getenv("STUDIO_TEST_CADDY")
        frontend = ["node_modules/.bin/vite", "--port", "5196"]
        if caddy:
            env["STUDIO_SETUP_TOKEN"] = env["TEST_SETUP_TOKEN"] = secrets.token_hex(20)
            env["STUDIO_HTTPS_HOST"] = "studio.example.test"
            env["STUDIO_STDIO_LAUNCHER"] = ""
            env["XDG_DATA_HOME"] = str(path / "caddy-data")
            env["XDG_CONFIG_HOME"] = str(path / "caddy-config")
            proxy = (root / "frontend/Caddyfile").read_text().replace(":8080 {", ":5196 {\n\tbind 127.0.0.1")
            proxy = proxy.replace("backend:8100", "127.0.0.1:8112")
            proxy = proxy.replace("root * /srv", 'root * "' + str(root / "frontend/dist") + '"')
            (path / "Caddyfile").write_text(proxy)
            frontend = [caddy, "run", "--config", str(path / "Caddyfile"), "--adapter", "caddyfile"]
        subprocess.run(
            [sys.executable, "-m", "app.bootstrap"],
            cwd=root / "backend",
            env=env,
            check=True,
        )
        children = []
        try:
            children.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "app.main:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "8112",
                        "--no-access-log",
                        "--no-proxy-headers",
                    ],
                    env=env,
                    cwd=root / "backend",
                )
            )
            children.append(
                subprocess.Popen(
                    frontend,
                    env=env,
                    cwd=root / "frontend",
                )
            )
            for _ in range(60):
                if any(proc.poll() is not None for proc in children):
                    raise RuntimeError("Test port unavailable")
                sleep(0.2)
                try:
                    with urlopen(env["API_ORIGIN"] + "/api/v1/session", timeout=2):
                        pass
                    with urlopen(
                        env["WEB_URL"] + "api/v1/session", timeout=2
                    ) as response:
                        if response.status == 200 and all(
                            proc.poll() is None for proc in children
                        ):
                            break
                except OSError:
                    continue
            else:
                raise RuntimeError("Temporary studio did not start")
            if caddy:
                host = env["STUDIO_HTTPS_HOST"]
                with httpx.Client(base_url=env["WEB_URL"], headers={"Host": host}, trust_env=False) as client:
                    schema = client.get("api/v1/ai/openapi.json").raise_for_status().json()
                    assert schema["servers"] == [{"url": "https://" + host}]
                    assert client.post("api/v1/login", headers={"Origin": "http://" + host}).status_code == 403
                    assert client.post("api/v1/login", headers={"Origin": "https://" + host}).status_code == 422
                    assert client.post("api/v1/login", headers={"Origin": "https://other.test"}).status_code == 403
            env.pop("TEST_COOKIE", None)
            env["TEST_COOKIE"] = subprocess.check_output(
                ["node", "tests/setup.mjs"], env=env, cwd=root / "frontend", text=True
            ).strip()
            subprocess.run(
                [sys.executable, "tests/mcp_flow.py"],
                cwd=root / "backend",
                env=env,
                check=True,
            )
            files = [
                "tests/ai-clients.test.mjs", "tests/ai-plugins.test.mjs", "tests/integrations.test.mjs", "tests/project-index.test.mjs",
                "tests/demo.test.mjs", "tests/studio.test.mjs", "tests/team.test.mjs",
                "tests/language.test.mjs", "tests/schedule.test.mjs", "tests/inputs.test.mjs", "tests/desk.test.mjs",
                "tests/collaboration.test.mjs", "tests/ink.test.mjs", "tests/markers.test.mjs",
                "tests/generation.test.mjs", "tests/issues.test.mjs", "tests/screening.test.mjs", "tests/review-pages.test.mjs", "tests/releases.test.mjs",
            ]
            if (Path(env["V10_ROOT"]) / "制作/锁定数据.json").is_file():
                files += ["tests/review.test.mjs", "tests/visual.test.mjs"]
            else:
                env.pop("V10_ROOT", None)
            reporter = ["--test-reporter=./tests/ci-reporter.mjs"] if env.get("GITHUB_ACTIONS") == "true" else []
            subprocess.run(
                ["node", "--test", "--test-concurrency=1", *reporter, *files],
                env=env,
                cwd=root / "frontend",
                check=True,
            )
        finally:
            for child in children:
                child.terminate()
            for child in children:
                child.wait(timeout=10)
