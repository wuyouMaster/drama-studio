"""Mount stateless Streamable HTTP on the existing origin and API lifecycle."""

import os
import re
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from mcp.server.fastmcp.exceptions import ToolError

from . import ai, genrun, playback
from .mcp_gateway import Gateway
from .mcp_server import MCP_PATH, build


def create_app():
    server = build()
    public_host = os.getenv("STUDIO_HTTPS_HOST", "").strip().lower()
    if public_host:
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*(?::[0-9]{1,5})?", public_host):
            raise ValueError("STUDIO_HTTPS_HOST must be a hostname with an optional port")
        security = server.settings.transport_security
        security.allowed_hosts.append(public_host)
        security.allowed_origins.append("https://" + public_host)
    transport = server.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app):
        async with server.session_manager.run():
            with playback.worker(), genrun.worker():
                yield

    app = FastAPI(title="Drama Studio", version="0.9.0", lifespan=lifespan)
    app.state.https_host = public_host
    app.router.routes.extend(transport.routes)

    # Keep internal requests on the typed AI router. Never forward browser cookies
    # or derive an upstream URL from an untrusted Host header.
    internal = FastAPI()
    internal.state.mcp_http = True
    internal.include_router(ai.router)

    @app.middleware("http")
    async def authorize_mcp(request: Request, call_next):
        if request.url.path != MCP_PATH:
            return await call_next(request)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=internal),
            base_url="http://studio/api/v1/ai/",
            headers={"Authorization": request.headers.get("authorization", "")},
        ) as client:
            gateway = Gateway(client)
            try:
                await gateway.refresh()
            except ToolError:
                return JSONResponse({"detail": "请使用有效的项目密钥"}, 401, headers={"WWW-Authenticate": "Bearer"})
            request.state.studio = gateway
            return await call_next(request)

    return app
