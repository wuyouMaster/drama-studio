"""Use the same authenticated /ai endpoints and receipts from either MCP transport."""

import json
import os
from contextlib import AsyncExitStack, ExitStack
from email.message import Message
from pathlib import Path
from tempfile import SpooledTemporaryFile
from urllib.parse import unquote

import anyio
import httpx
from mcp.server.fastmcp.exceptions import ToolError
from sqlalchemy.exc import SQLAlchemyError

from . import ai, mcp_files, studio_cli


class Gateway:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.workspace: ai.Workspace | None = None

    @property
    def key_id(self):
        return self.workspace.key_id

    @property
    def can_write(self):
        return self.workspace.scope == "deliver"

    @staticmethod
    def check(response):
        if response.status_code != 200:
            try:
                msg = response.json()
                detail = " ".join([msg["detail"], *msg.get("fields", [])])
            except (ValueError, KeyError, TypeError):
                detail = "请检查服务地址与项目密钥"
            raise ToolError(f"HTTP {response.status_code} · {detail}")

    async def get(self, path, **params):
        res = await self.client.get(path, params={k: v for k, v in params.items() if v is not None})
        self.check(res)
        return res.json()

    async def refresh(self):
        self.workspace = ai.Workspace.model_validate(await self.get("project"))
        return self.workspace

    async def note_activity(self):
        # A failed report or an older server must never turn an already committed
        # delivery into a failed tool call.
        try:
            await self.client.put("mcp-activity", timeout=3)
        except (httpx.HTTPError, SQLAlchemyError):
            pass

    async def write(self, path, request_id, *, payload=None, params=None, uploads=None, note=None):
        if not self.can_write:
            raise ToolError("需要制作交付密钥")
        with ExitStack() as stack:
            files = []
            for slot, name in uploads or []:
                stream = stack.enter_context(mcp_files.upload_file(self.key_id, name, slot))
                files.append((slot, (name, stream)))
            if sum(os.fstat(stream.fileno()).st_size for slot, (_, stream) in files if slot == "image") > 256 * 1024**2:
                raise ToolError("参考图合计不能超过 256 MB")
            try:
                data = {"note": note} if note is not None else {}
                if studio_cli.needs_parts(files):
                    data["staged"] = await studio_cli.multipart(self.client, files)
                    files = []
                elif files:
                    plan = await self.client.post(
                        "uploads",
                        json=[
                            {"slot": slot, "name": name, "size": os.fstat(stream.fileno()).st_size}
                            for slot, (name, stream) in files
                        ],
                    )
                    self.check(plan)
                    grants = plan.json()["uploads"]
                    if grants:
                        async with httpx.AsyncClient(timeout=180, trust_env=False) as external:
                            for grant, (_, file) in zip(grants, files, strict=True):
                                if not grant["url"].startswith("https://"):
                                    raise ToolError("OSS 上传地址必须为 HTTPS")
                                sent = await external.post(grant["url"], data=grant["fields"], files={"file": file})
                                if not sent.is_success:
                                    raise ToolError("OSS 直传失败，请检查权限和网络")
                        data["staged"] = json.dumps([g["ticket"] for g in grants])
                        files = []
                res = await self.client.post(
                    path,
                    params=params,
                    headers={"Idempotency-Key": request_id},
                    json=payload,
                    data=data or None,
                    files=files or None,
                )
            except httpx.HTTPError:
                raise ToolError("连接中断，请先用 get_receipt 查询原请求编号") from None
            self.check(res)
            return ai.Receipt.model_validate(res.json())

    async def download(self, path, preview):
        async with AsyncExitStack() as stack:
            res = await stack.enter_async_context(self.client.stream("GET", path))
            if res.status_code == 307:
                url = res.headers["location"]
                if not url.startswith("https://"):
                    raise ToolError("云端素材地址必须为 HTTPS")
                # Never forward the project's Bearer key to OSS or CDN.
                external = await stack.enter_async_context(httpx.AsyncClient(timeout=180, trust_env=False))
                res = await stack.enter_async_context(external.stream("GET", url))
            if res.status_code != 200:
                await res.aread()
                self.check(res)
            msg = Message()
            msg["content-disposition"] = res.headers.get("content-disposition", "")
            suffix = Path(unquote(msg.get_filename("") or "")).suffix.lower()
            if not suffix and Path(res.url.path).suffix.lower() in mcp_files.MEDIA:
                suffix = Path(res.url.path).suffix.lower()
            if not suffix:
                suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(
                    res.headers.get("content-type")
                )
            with SpooledTemporaryFile(max_size=4 * 1024**2) as temp:
                async for chunk in res.aiter_bytes(chunk_size=1024 * 1024):
                    temp.write(chunk)
                return await anyio.to_thread.run_sync(mcp_files.save_download, self.key_id, temp, suffix, preview)
