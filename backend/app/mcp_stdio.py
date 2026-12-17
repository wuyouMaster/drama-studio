"""Launch as a child process of a local MCP client."""

import asyncio
import os

import httpx
from mcp.server.fastmcp.exceptions import ToolError

from .mcp_gateway import Gateway
from .mcp_server import build


async def main():
    secret = os.getenv("STUDIO_TOKEN")
    if not secret:
        raise SystemExit("请向 MCP 进程提供 STUDIO_TOKEN")
    url = httpx.URL(os.getenv("STUDIO_URL", "http://127.0.0.1:5186"))
    if (
        (url.scheme != "https" and not (url.scheme == "http" and url.host in {"127.0.0.1", "localhost", "::1"}))
        or not url.host
        or url.userinfo
        or url.path != "/"
        or url.query
        or url.fragment
    ):
        raise SystemExit("STUDIO_URL 只接受本机 HTTP 或可信 HTTPS 站点根地址")
    async with httpx.AsyncClient(
        base_url=url.join("/api/v1/ai/"),
        headers={"Authorization": "Bearer " + secret},
        timeout=180,
        trust_env=False,
        follow_redirects=False,
    ) as client:
        gateway = Gateway(client)
        try:
            await gateway.refresh()
        except (httpx.HTTPError, ToolError, ValueError):
            raise SystemExit("无法连接制片台，请检查服务地址与项目密钥") from None
        await build(gateway).run_stdio_async()


if __name__ == "__main__":
    asyncio.run(main())
