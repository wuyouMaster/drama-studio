"""Executed inside the D05 Linux sandbox only. No credentials in arguments, output or image."""

import asyncio
import json
import os
import sys
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile


def table_versions(conn):
    """Canonical checksums of the stopped, synthetic application before any remapping."""
    from sqlalchemy import inspect, text

    conn.execute(text("SET LOCAL TIME ZONE 'UTC'"))
    snapshot = {}
    for name in inspect(conn).get_table_names(schema="public"):
        table = conn.dialect.identifier_preparer.quote(name)
        rows = sorted(conn.scalars(text(f"SELECT to_jsonb(t)::text FROM public.{table} AS t")))
        snapshot[name] = [len(rows), sha256("\n".join(rows).encode()).hexdigest()]
    return snapshot


async def verify(stage):
    import httpx
    from app.access import COOKIE
    from app.db import engine
    from app.main import app
    from sqlalchemy import text

    data = Path("/data")
    report = json.loads((data / "report.json").read_bytes())
    index = report["files"]
    assert Path(sys.modules["app"].__file__).parent.parent == Path.cwd()
    measured = {
        str(p.relative_to(data)): sha256(p.read_bytes()).hexdigest()
        for folder in ("media", "config")
        for p in (data / folder).rglob("*")
        if p.is_file()
    }
    assert measured == index and index
    assert os.environ["POSTGRES_DB"] == "drill"
    with engine().begin() as con:
        assert con.scalar(text("select current_database()")) == "drill"
        assert con.scalar(text("show transaction_read_only")) == ("on" if stage == "rollback" else "off")
        if stage == "restore":
            observed = table_versions(con)
            assert observed == report["tables"], [t for t in observed if observed[t] != report["tables"].get(t)]
            print(
                json.dumps(
                    {
                        "tables": len(observed),
                        "records": sum(item[0] for item in observed.values()),
                        "verified_db": True,
                    }
                )
            )
            rows = con.execute(text("select id,root from boards")).all()
            assert rows == [(report["board"], str(Path(report["media_root"]) / report["board"]))]
            con.execute(
                text("update boards set root=:root where id=:id"),
                {"root": str(data / "media" / report["board"]), "id": report["board"]},
            )
        assert con.scalar(text("select count(*) from releases")) == 2
        assert con.scalar(text("select count(*) from release_events where action='签收交付'")) == 6
        assert con.scalar(text("select count(*) from media_versions where slot='video'")) == 38
        assert con.scalar(text("select count(*) from tasks where status='已完成'")) == 36
        assert con.scalar(text("select count(*) from review_issues where status='已复核'")) == 10
        pg = con.scalar(text("show server_version"))
    path = "projects/" + report["project"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://drill/api/v1/") as client:
        if stage == "restore":
            login = json.load(sys.stdin)
            (await client.post("login", json=login)).raise_for_status()
            (data / "session").write_text(client.cookies[COOKIE])
        else:
            client.cookies.set(COOKIE, (data / "session").read_text())

        async def get(url):
            return (await client.get(url)).raise_for_status()

        assert (await get("storage")).json()["prefix"] == "pilot-archive"
        assert (await get("projects")).json()[0]["id"] == report["project"]
        assert len((await get(path + "/reviews")).json()["shots"]) == 30
        assert len((await get(path + "/tasks")).json()["tasks"]) == 36
        counts = (await get("desk?project=" + report["project"])).json()["progress"]
        assert all(value["done"] == value["total"] == 30 for value in [counts["delivery"], counts["picture"]])
        summaries = (await get(path + "/releases")).json()["releases"]
        assert len(summaries) == 2 and all(r["receivers"] == 3 and not r["invalid"] for r in summaries)
        originals = 0
        for batch in report["releases"]:
            link = path + "/releases/" + batch["id"]
            manifest = (await get(link + "/manifest.json")).content
            assert sha256(manifest).hexdigest() == batch["digest"]
            zipdata = (await get(link + "/package.zip")).content
            assert sha256(zipdata).hexdigest() == batch["zip_sha256"]
            with ZipFile(BytesIO(zipdata)) as files:
                assert files.read("manifest.json") == manifest
                for row in json.loads(manifest)["rows"]:
                    for slot in ("video", "audio"):
                        entry = row[slot]
                        if entry:
                            src = files.read(entry["filename"])
                            assert sha256(src).hexdigest() == entry["sha256"]
                            originals += 1
            if "delta_sha256" in batch:
                patch = (await get(link + "/package.zip?delta=true")).content
                assert sha256(patch).hexdigest() == batch["delta_sha256"]
            if stage != "rollback":
                assert (await client.post(link + "/verify")).raise_for_status().json()["ok"]
        assert originals == 60
    print(
        json.dumps(
            {
                "stage": stage,
                "pg": pg,
                "files": len(index),
                "original_checks": originals,
                "releases": 2,
                "receipts": 6,
                "tasks": 36,
                "readonly": stage == "rollback",
            }
        )
    )


def run():
    if os.environ.get("STUDIO_ISOLATED") != "D05" or not Path("/.dockerenv").exists():
        raise SystemExit("Run via restore.py")
    stage = sys.argv[1]
    if stage == "unseal":
        import tarfile

        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        key = sys.stdin.buffer.read(32)
        nonce = sys.stdin.buffer.read(12)
        raw = AESGCM(key).decrypt(nonce, sys.stdin.buffer.read(), b"D05")
        with tarfile.open(fileobj=BytesIO(raw)) as tar:
            tar.extractall("/data", filter="data")
        sys.stdout.buffer.write(Path("/data/studio.dump").read_bytes())
    else:
        asyncio.run(verify(stage))


if __name__ == "__main__":
    run()
