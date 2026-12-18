# /// script
# requires-python = ">=3.10"
# dependencies = ["httpx>=0.28,<1"]
# ///
"""Drama Studio project client. Run with uv run studio_cli.py --help."""

import argparse
import asyncio
import hashlib
import json
import os
import re
from contextlib import ExitStack
from pathlib import Path
from uuid import UUID

import httpx

CHUNK = 4 * 1024**2


def needs_parts(files):
    return any(os.fstat(f.fileno()).st_size > CHUNK for _, (_, f) in files)


def manifest(slot, name, f):
    f.seek(0)
    hashes = [hashlib.md5(part, usedforsecurity=False).hexdigest() for part in iter(lambda: f.read(CHUNK), b"")]
    return {"file": {"slot": slot, "name": name, "size": f.tell()}, "md5": hashes}


async def multipart(client, files):
    tickets = []
    async with httpx.AsyncClient(timeout=180, trust_env=False) as external:
        for slot, (name, f) in files:
            spec = await asyncio.to_thread(manifest, slot, name, f)
            plan = (await client.post("transfers", json=spec)).raise_for_status().json()
            path = "transfers/" + plan["id"]
            for part in plan["missing"]:
                n = part["number"]
                f.seek((n - 1) * CHUNK)
                chunk = await asyncio.to_thread(f.read, CHUNK)
                if part["url"]:
                    if not part["url"].startswith("https://"):
                        raise httpx.HTTPError("OSS 上传地址必须为 HTTPS")
                    response = await external.put(part["url"], headers=part["headers"], content=chunk)
                else:
                    response = await client.post(f"{path}/parts/{n}", files={"file": ("part", chunk)})
                response.raise_for_status()
            result = (await client.post(path + "/complete")).raise_for_status().json()
            tickets.append(result["ticket"])
    return json.dumps(tickets)


async def stage(client, files):
    async with httpx.AsyncClient(
        base_url=client.base_url,
        headers={"Authorization": client.headers["Authorization"]},
        trust_env=False,
        timeout=180,
    ) as api:
        return await multipart(api, files)


def identifier(value):
    if not re.fullmatch(r"[A-Za-z0-9_:.-]{1,100}", value) or value in (".", ".."):
        raise argparse.ArgumentTypeError("无效的 ID")
    return value


def main():
    parser = argparse.ArgumentParser(description="从环境变量 STUDIO_TOKEN 获取项目密钥。STUDIO_URL 指定站点根地址。")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("project", help="项目与分集")
    commands.add_parser("resources", help="人物、场景和道具")
    shots = commands.add_parser("shots", help="列出分镜，可指定镜号")
    shots.add_argument("episode", type=identifier)
    shots.add_argument("--code")
    commands.add_parser("shot", help="分镜详情").add_argument("id", type=UUID)
    commands.add_parser("receipt", help="查询交付回执").add_argument("key", type=identifier)
    delivery = commands.add_parser("deliver", help="向已有镜头交付文件")
    delivery.add_argument("id", type=UUID)
    delivery.add_argument("--shot-revision", type=int, help="生成时 getShot 返回的 shot_revision")
    delivery.add_argument("--revision", type=int, required=True, help="生成时 getShot 返回的 revision")
    delivery.add_argument("--key", required=True, type=identifier, help="该次交付唯一请求编号，重试时复用")
    delivery.add_argument("--note", default="")
    delivery.add_argument("--replaces", type=UUID, help="返工旧版视频 ID")
    slots = {"start": "S", "end": "E", "audio": "audio", "video": "video"}
    for name in slots:
        delivery.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    secret = os.getenv("STUDIO_TOKEN")
    if not secret:
        parser.error("请先在运行环境配置 STUDIO_TOKEN")
    base = httpx.URL(os.getenv("STUDIO_URL", "http://127.0.0.1:5186"))
    if (
        (base.scheme != "https" and not (base.scheme == "http" and base.host in {"127.0.0.1", "localhost", "::1"}))
        or base.path != "/"
        or base.query
        or base.fragment
        or base.userinfo
    ):
        parser.error("请使用本机 HTTP 或可信 HTTPS 站点根地址")
    with (
        httpx.Client(
            base_url=str(base).rstrip("/") + "/api/v1/ai/",
            headers={"Authorization": "Bearer " + secret},
            timeout=180,
            trust_env=False,
            follow_redirects=False,
        ) as client,
        ExitStack() as stack,
    ):
        cmd = args.command
        if cmd == "deliver":
            files = {}
            for name, slot in slots.items():
                if path := getattr(args, name):
                    files[slot] = (path.name, stack.enter_context(path.open("rb")))
            if not files:
                parser.error("请指定 --start、--end、--audio 或 --video")
            params = {"revision": args.revision}
            if args.shot_revision is not None:
                params["shot_revision"] = args.shot_revision
            if args.replaces:
                params["replaces"] = str(args.replaces)
            form = {"note": args.note}
            if needs_parts(files.items()):
                form["staged"] = asyncio.run(stage(client, files.items()))
                files = {}
            else:
                plan = client.post(
                    "uploads",
                    json=[
                        {"name": name, "slot": slot, "size": os.fstat(stream.fileno()).st_size}
                        for slot, (name, stream) in files.items()
                    ],
                )
                if plan.status_code != 200:
                    if "application/json" in plan.headers.get("content-type", ""):
                        print(json.dumps(plan.json(), ensure_ascii=False))
                        return 1
                    raise SystemExit(f"申请上传失败，HTTP {plan.status_code}")
                grants = plan.json()["uploads"]
                if grants:
                    with httpx.Client(timeout=180, trust_env=False, follow_redirects=False) as external:
                        for grant, file in zip(grants, files.values(), strict=True):
                            if not grant["url"].startswith("https://"):
                                raise SystemExit("OSS 上传地址必须使用 HTTPS")
                            sent = external.post(grant["url"], data=grant["fields"], files={"file": file})
                            if not sent.is_success:
                                raise SystemExit(f"OSS 直传失败，HTTP {sent.status_code}")
                    form["staged"] = json.dumps([g["ticket"] for g in grants])
                    files = {}
            res = client.post(
                f"shots/{args.id}/deliveries",
                params=params,
                headers={"Idempotency-Key": args.key},
                data=form,
                files=files or None,
            )
        elif cmd == "shots":
            res = client.get(f"episodes/{args.episode}/shots", params={"code": args.code} if args.code else {})
        elif cmd == "shot":
            res = client.get(f"shots/{args.id}")
        elif cmd == "receipt":
            res = client.get(f"receipts/{args.key}")
        else:
            res = client.get(cmd)
        if "application/json" not in res.headers.get("content-type", ""):
            raise SystemExit(f"HTTP {res.status_code}，请检查 STUDIO_URL 和反向代理")
        print(json.dumps(res.json(), ensure_ascii=False, indent=2))
        return 0 if res.is_success else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except httpx.HTTPError:
        raise SystemExit("连接失败。如已发起交付，请先用 receipt 查询原请求。重新执行原命令可续传。") from None
