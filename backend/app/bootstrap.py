"""Prepare the local instance. An explicit import is required to refresh a board."""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from .db import engine
from .import_v10 import BOARD_ID, PROFILE, import_board, seed_catalog, seed_episodes
from .models import Board

if __name__ == "__main__":
    command.upgrade(Config("alembic.ini"), "head")
    with Session(engine()) as db, db.begin():
        source = os.getenv("V10_ROOT") or PROFILE.get("root")
        if source and not db.get(Board, BOARD_ID) and (Path(source) / "制作/锁定数据.json").is_file():
            import_board(db, Path(source), BOARD_ID)
        seed_episodes(db)
        seed_catalog(db)
