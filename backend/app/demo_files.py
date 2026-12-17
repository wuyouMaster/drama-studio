"""Copy only the packaged Tide Line fixtures into the new, editable episodes."""

import shutil
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .episodes import media_dir
from .models import Asset

BUNDLE = Path(__file__).with_name("tideline")
FILES = tuple(
    f"{name}.{ext}"
    for name in ("train", "window", "station", "lighthouse", "port", "tunnel")
    for ext in ("webp", "mp4")
)


def board_root(board_id):
    return media_dir() / board_id


def install(board_id):
    root = board_root(board_id)
    for filename in FILES:
        source = BUNDLE / filename
        if source.is_symlink() or not source.is_file() or not source.stat().st_size:
            raise FileNotFoundError(filename)
        dest = root / filename
        shutil.copyfile(source, dest)


def asset(db, board_id, filename):
    dest = board_root(board_id) / filename
    item = Asset(
        id=uuid4(),
        board_id=board_id,
        path=filename,
        byte_size=dest.stat().st_size,
        checksum=sha256(dest.read_bytes()).hexdigest(),
    )
    db.add(item)
    db.flush()
    return item


def photo(board_id, filename):
    return {
        "id": str(uuid4()),
        "board": board_id,
        "name": filename,
        "path": filename,
        "size": (board_root(board_id) / filename).stat().st_size,
    }
