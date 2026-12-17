import os
from functools import cache
from pathlib import Path

from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session


@cache
def engine():
    url = os.getenv("DATABASE_URL")
    if not url and os.getenv("POSTGRES_HOST"):
        url = URL.create(
            "postgresql+psycopg",
            username=os.environ["POSTGRES_USER"],
            password=os.environ["POSTGRES_PASSWORD"],
            host=os.environ["POSTGRES_HOST"],
            port=int(os.getenv("POSTGRES_PORT", "5432")),
            database=os.environ["POSTGRES_DB"],
        )
        return create_engine(url, pool_pre_ping=True)
    if not url:
        from pgserver import get_server

        folder = Path(__file__).resolve().parents[2] / ".local" / "pg"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        url = get_server(folder).get_uri()
    return create_engine(url.replace("postgresql://", "postgresql+psycopg://", 1), pool_pre_ping=True)


def session():
    with Session(engine()) as db:
        try:
            yield db
        finally:
            for f in db.info.get("part_streams", []):
                f.close()
