"""Serve the same reviewed skill sources for all three workspace layouts."""

import re
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from fastapi import APIRouter, HTTPException, Response

router = APIRouter(prefix="/api/v1/ai/skills", include_in_schema=False)
VERSION = "1.0.0"
ROOT = Path(__file__).with_name("skills")
NAMES = (
    "zhiguang",
    "zg-inspect",
    "zg-storyboard",
    "zg-assets",
    "zg-prepare",
    "zg-deliver",
    "zg-rework",
    "zg-continuity",
    "zg-report",
)
WORKSPACES = {"codex": ".agents", "claude": ".claude", "antigravity": ".agents"}


def sources():
    # The two plain, single-line front matter fields are part of this bundle's
    # format. Never walk the workspace or derive a filesystem path from a request.
    for name in NAMES:
        path = ROOT / name / "SKILL.md"
        try:
            if ROOT.is_symlink() or path.parent.is_symlink() or path.is_symlink() or not path.is_file():
                raise ValueError
            data = path.read_bytes()
            header = re.match(r"---\r?\nname: ([a-z0-9-]+)\r?\ndescription: ([^\r\n]+)\r?\n---\r?\n", data.decode())
            if not header or header[1] != name or not header[2].strip():
                raise ValueError
        except (OSError, ValueError):
            raise HTTPException(503, "官方技能包不完整，请检查部署") from None
        yield name, header[2], data


@router.get("")
def manifest():
    return {"version": VERSION, "skills": [{"name": n, "description": d} for n, d, _ in sources()]}


@router.get("/{client}.zip")
def download(client: str):
    if client not in WORKSPACES:
        raise HTTPException(404, "不支持的客户端")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, _, data in sources():
            # Fixed timestamps and permissions keep archives reproducible and
            # avoid leaking host paths, ownership or local modification times.
            entry = ZipInfo(f"{WORKSPACES[client]}/skills/{name}/SKILL.md")
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    return Response(
        buffer.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="zhiguang-skills-{VERSION}-{client}.zip"',
            "X-Content-Type-Options": "nosniff",
        },
    )
