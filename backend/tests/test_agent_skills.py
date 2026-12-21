"""Check the public bundle and project-scoped, credential-free activity metadata."""

import shutil
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ListToolsRequest
from test_library import AI, api_key

from app import agent_skills
from app.main import app
from app.mcp_gateway import Gateway
from app.mcp_server import build

pytest_plugins = ["test_library"]
pytestmark = pytest.mark.anyio
SKILLS = AI + "/skills"
REPO = Path(__file__).resolve().parents[2]
NAMES = {
    "zhiguang",
    "zg-inspect",
    "zg-storyboard",
    "zg-assets",
    "zg-prepare",
    "zg-deliver",
    "zg-rework",
    "zg-continuity",
    "zg-report",
}


async def test_distribution_notices():
    notice = (REPO / "LICENSE").read_bytes()
    assert b"SPDX-License-Identifier: LicenseRef-MITNC-1.0" in notice
    assert (REPO / "backend/LICENSE").read_bytes() == notice
    assert (REPO / "frontend/public/LICENSE.txt").read_bytes() == notice
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        response = (await http.get(AI + "/studio_cli.py")).raise_for_status()
        assert 'filename="studio_cli.py"' in response.headers["content-disposition"]
        assert response.content.splitlines()[-len(notice.splitlines()) :] == [b"# " + s for s in notice.splitlines()]
        compile(response.content, "studio_cli.py", "exec")
        spec = (await http.get(AI + "/openapi.json")).raise_for_status().json()
        assert spec["info"]["license"]["identifier"] == "LicenseRef-MITNC-1.0"


async def test_public_agent_skills(tmp_path, monkeypatch):
    bundle = tmp_path / "skills"
    shutil.copytree(agent_skills.ROOT, bundle)
    monkeypatch.setattr(agent_skills, "ROOT", bundle)
    (bundle / "zhiguang" / ".env").write_text("private-only")
    (bundle / "other").mkdir()
    (bundle / "other" / "SKILL.md").write_text("private-only")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        response = await http.get(SKILLS)
        manifest = response.raise_for_status().json()
        assert set(manifest) == {"version", "skills"} and manifest["version"] == "1.0.0"
        descriptions = {item["name"]: item["description"] for item in manifest["skills"]}
        assert len(manifest["skills"]) == 9 and descriptions.keys() == NAMES
        assert "private-only" not in response.text and str(bundle) not in response.text
        for client, folder in (("codex", ".agents"), ("claude", ".claude"), ("antigravity", ".agents")):
            url = SKILLS + f"/{client}.zip"
            response = (await http.get(url)).raise_for_status()
            assert response.headers["content-type"] == "application/zip"
            assert "attachment" in response.headers["content-disposition"]
            assert response.content == (await http.get(url)).content
            with ZipFile(BytesIO(response.content)) as archive:
                assert sorted(archive.namelist()) == sorted(
                    f"{folder}/skills/{name}/{file}" for name in NAMES for file in ("LICENSE", "SKILL.md")
                )
                for name, description in descriptions.items():
                    assert archive.read(f"{folder}/skills/{name}/LICENSE") == (REPO / "LICENSE").read_bytes()
                    path = f"{folder}/skills/{name}/SKILL.md"
                    content = archive.read(path)
                    assert content == (bundle / name / "SKILL.md").read_bytes()
                    assert f"description: {description}" in content.decode()
                    assert b"/Users/" not in content and b"private-only" not in content
        assert (await http.get(SKILLS + "/unknown.zip")).status_code == 404
        assert (await http.get(SKILLS + "/codex%2Fother.zip")).status_code == 404
        link = bundle / "zhiguang" / "SKILL.md"
        link.rename(tmp_path / "external.md")
        link.symlink_to(tmp_path / "external.md")
        for url in (SKILLS, SKILLS + "/claude.zip"):
            result = await http.get(url)
            assert result.status_code == 503 and str(tmp_path) not in result.text


async def test_stdio_activity_is_per_key_and_distinct_from_api(production, tmp_path, monkeypatch):
    http, project, _, _ = production
    monkeypatch.setenv("STUDIO_MCP_ROOT", str(tmp_path / "exchange"))
    auth = await api_key(http, project, "read")
    second = await api_key(http, project)
    keys = project + "/api-keys"

    async def activity():
        response = (await http.get(keys)).raise_for_status()
        assert "digest" not in response.text and auth["Authorization"][7:] not in response.text
        items = {item["scope"]: item for item in response.json()["items"]}
        assert items["deliver"]["last_mcp_at"] is items["deliver"]["last_mcp_transport"] is None
        return items["read"]

    assert (await http.put(AI + "/mcp-activity")).status_code == 401
    foreign = (await http.get(AI + "/project", headers=second)).json()["key_id"]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test" + AI + "/", headers=auth
    ) as client:
        gateway = Gateway(client)
        await gateway.refresh()
        server = build(gateway)
        initial = await activity()
        assert initial["last_mcp_at"] is initial["last_mcp_transport"] is None
        with pytest.raises(ToolError):
            await server.call_tool("deliver_shot", {})
        await server.list_tools(None)
        assert await activity() == initial
        assert len(await server.list_tools(ListToolsRequest())) == 9
        listed = await activity()
        assert listed["last_mcp_transport"] == "stdio" and datetime.fromisoformat(listed["last_mcp_at"]).tzinfo
        await server.call_tool("get_project", {})
        called = datetime.fromisoformat((await activity())["last_mcp_at"])
        assert called > datetime.fromisoformat(listed["last_mcp_at"])
        spoof = {"key_id": foreign, "transport": "http", "last_mcp_at": "2070-01-01T00:00:00Z"}
        assert (await client.put("mcp-activity", json=spoof)).status_code == 204
        current = await activity()
        assert current["last_mcp_transport"] == "stdio" and current["last_mcp_at"] != spoof["last_mcp_at"]
        assert (await http.delete(keys + "/" + current["id"])).is_success
        assert (await client.put("mcp-activity")).status_code == 401
        with pytest.raises(ToolError):
            await server.list_tools(ListToolsRequest())
        assert (await activity())["last_mcp_at"] == current["last_mcp_at"]


async def test_activity_report_failure_does_not_break_tool_result():
    def unavailable(request):
        raise httpx.ConnectError("unreachable")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unavailable), base_url="http://test") as client:
        await Gateway(client).note_activity()
