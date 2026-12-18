"""End-to-end MCP clients. Run only through scripts/test-studio.py."""

import asyncio
import os
from pathlib import Path
from shutil import copyfile

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from PIL import Image


async def call(session, name, **params):
    result = await session.call_tool(name, params)
    assert not result.isError, str(result.content)[:360]
    return result.structuredContent


async def rejected(session, name, **params):
    result = await session.call_tool(name, params)
    assert result.isError, name


async def main():
    assert os.environ.get("STUDIO_ISOLATED") == "yes"
    site = os.environ["WEB_URL"]
    assert site == "http://127.0.0.1:5196/"
    endpoint = site + "api/v1/mcp"
    async with httpx.AsyncClient(
        base_url=site + "api/v1/", trust_env=False, cookies={"studio_session": os.environ["TEST_COOKIE"]}
    ) as web:
        assert (await web.post(endpoint, json={})).status_code == 401
        project = (
            (await web.post("projects", json={"title": "MCP 工作室", "first_episode": "开场"}))
            .raise_for_status()
            .json()
        )
        keys = f"projects/{project['id']}/api-keys"

        async def issue(scope):
            return (await web.post(keys, json={"name": "原生测试", "scope": scope})).raise_for_status().json()

        maker = await issue("deliver")
        reader = await issue("read")

        def auth(k):
            return {"Authorization": "Bearer " + k["secret"]}

        async def transport(key):
            listing = (await web.get(keys)).raise_for_status().json()["items"]
            item = next(row for row in listing if row["id"] == key["id"])
            assert bool(item["last_mcp_at"]) == bool(item["last_mcp_transport"])
            return item["last_mcp_transport"]

        headers = auth(maker)
        if host := os.getenv("STUDIO_HTTPS_HOST"):
            headers.update({"Host": host, "Origin": "https://" + host})
        async with (
            httpx.AsyncClient(headers=headers, trust_env=False) as client,
            streamable_http_client(endpoint, http_client=client) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            assert (await session.initialize()).serverInfo.name == "Drama Studio"
            assert await transport(maker) is None
            tools = (await session.list_tools()).tools
            assert await transport(maker) == "http" and await transport(reader) is None
            assert len(tools) == 15
            assert {
                tool.name for tool in tools if not tool.annotations.readOnlyHint and tool.annotations.idempotentHint
            } == {"prepare_batch", "create_resource", "append_photos", "create_shot", "link_resources", "deliver_shot"}
            assert (await session.list_resources()).resources
            assert (await session.read_resource("studio://guide/production")).contents
            assert (await session.list_prompts()).prompts[0].name == "prepare_shot"
            assert (await session.get_prompt("prepare_shot", {"episode_number": "1", "shot_code": "A01"})).messages
            info = await call(session, "get_project")
            assert info["id"] == project["id"]
            folder = Path(info["exchange_dir"])
            assert folder == Path(os.environ["STUDIO_MCP_ROOT"]) / maker["id"]
            copyfile(os.environ["TEST_LARGE"], folder / "take.mp4")
            Image.new("RGB", (90, 72), "teal").save(folder / "定妆.png")
            (folder / "link.png").symlink_to(folder / "定妆.png")
            assert len((await call(session, "list_files"))["files"]) == 2
            person = await call(
                session, "create_resource", request_id="person", resource={"name": "小夏", "kind": "人物"}
            )
            photo_args = {"request_id": "reference", "resource_id": person["id"], "revision": person["revision"]}
            for name in ("../outside.png", "link.png", "/tmp/image.png"):
                await rejected(session, "append_photos", **photo_args, filenames=[name])
            photos = await call(session, "append_photos", **photo_args, filenames=["定妆.png", "定妆.png"])
            assert len(photos["photos"]) == 2
            refs = await call(session, "list_resources")
            assert refs["items"][0]["id"] == person["id"]
            image = await session.call_tool("get_photo", {"resource_id": person["id"], "photo_id": photos["photos"][0]})
            assert not image.isError and any(c.type == "image" for c in image.content), str(image.content)[:280]
            ep = project["episode"]
            shot = await call(
                session,
                "create_shot",
                request_id="shot-01",
                episode_id=ep,
                revision=1,
                shot={"场": "A", "场次": {"title": "雨夜"}, "镜号": "A01", "净帧": 48, "动作": "回首"},
            )
            sid = shot["id"]
            assert (await call(session, "list_shots", episode_id=ep))["shots"][0]["id"] == sid
            await call(
                session,
                "link_resources",
                request_id="link",
                shot_id=sid,
                revision=2,
                shot_revision=1,
                resource_ids=[person["id"]],
            )
            brief = await call(session, "get_shot", shot_id=sid)
            assert brief["resources"] == [person["id"]] and brief["shot_revision"] == 2
            args = {
                "request_id": "take-1",
                "shot_id": sid,
                "revision": 3,
                "shot_revision": brief["shot_revision"],
                "start": "定妆.png",
                "video": "take.mp4",
            }
            prepared = await call(
                session,
                "prepare_batch",
                request_id="freeze",
                label="镜头输入",
                shots=[{"shot_id": sid, "shot_revision": brief["shot_revision"]}],
            )
            batch = await call(session, "get_batch", batch_id=prepared["id"])
            assert batch["items"][0]["inputs"]["script"]["动作"] == "回首"
            assert batch["items"][0]["receipt"] is None
            receipt = await call(session, "deliver_shot", **args)
            video = receipt["versions"][1]
            assert video["review"] == "待审核" and not video["active"]
            assert receipt == await call(session, "deliver_shot", **args)
            assert receipt == await call(session, "get_receipt", request_id="take-1")
            await rejected(session, "deliver_shot", **args, note="不同内容")
            await rejected(session, "deliver_shot", **{**args, "request_id": "stale"})
            await call(session, "get_version_file", version_id=video["id"])
            assert next(folder.glob("studio-*.mp4")).read_bytes() == (folder / "take.mp4").read_bytes()
            route = f"episodes/{ep}/shots/{sid}/versions/{video['id']}/reviews?revision=4"
            (await web.post(route, json={"action": "退回返工", "message": "调整曝光"})).raise_for_status()
            async with (
                httpx.AsyncClient(headers=auth(reader), trust_env=False) as other,
                streamable_http_client(endpoint, http_client=other) as (rr, rw, _),
                ClientSession(rr, rw) as read,
            ):
                await read.initialize()
                assert len((await read.list_tools()).tools) == 9
                assert await transport(reader) == "http"
                assert len((await session.list_tools()).tools) == 15
                await rejected(read, "deliver_shot", **args)
                await rejected(read, "prepare_batch", request_id="denied", label="不可交付", shots=[{"shot_id": sid}])
                await rejected(read, "get_batch", batch_id=prepared["id"])
                assert not (await call(read, "list_files"))["files"]
                await rejected(read, "get_receipt", request_id="take-1")
        print("HTTP MCP · tools, resource, prompt, photos, media, replay and scope passed", flush=True)
        params = StdioServerParameters(
            command=str(Path(__file__).resolve().parents[2] / "scripts" / "studio-mcp"),
            env={"STUDIO_TOKEN": maker["secret"], "STUDIO_URL": site, "STUDIO_MCP_ROOT": os.environ["STUDIO_MCP_ROOT"]},
        )
        async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
            await session.initialize()
            assert len((await session.list_tools()).tools) == 15
            assert await transport(maker) == "stdio" and await transport(reader) == "http"
            detail = await call(session, "get_shot", shot_id=sid)
            assert detail["feedback"][0]["message"] == "调整曝光"
            await rejected(session, "deliver_shot", request_id="missing", shot_id=sid, revision=5, video="take.mp4")
            result = await call(
                session,
                "deliver_shot",
                request_id="take-2",
                shot_id=sid,
                revision=5,
                video="take.mp4",
                replaces=video["id"],
                note="已调整曝光",
            )
            assert result["versions"][0]["review"] == "待复审"
            # Resume the HTTP-created batch from stdio, then find the same version on the web.
            args = {
                "request_id": "resume",
                "shot_id": sid,
                "revision": 3,
                "batch_id": prepared["id"],
                "video": "take.mp4",
                "job": "vendor-17",
            }
            received = await call(session, "deliver_shot", **args)
            assert received == await call(session, "deliver_shot", **args)
            after = await call(session, "get_batch", batch_id=prepared["id"])
            assert after["items"][0]["receipt"]["version"] == received["versions"][0]["id"]
            page = (await web.get(f"projects/{project['id']}/batches/{prepared['id']}")).raise_for_status().json()
            assert page["items"] == after["items"]
            (await web.delete(keys + "/" + maker["id"])).raise_for_status()
            await rejected(session, "list_files")
            assert (await web.post(endpoint, headers=auth(maker), json={})).status_code == 401
        print("stdio MCP · video rework, revocation passed", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
