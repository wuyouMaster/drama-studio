"""Import a locked V10 delivery without writing to its source tree."""

import argparse
import csv
import json
import os
from hashlib import file_digest
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import delete
from sqlalchemy.orm import Session

from .db import engine
from .library import resolve_asset
from .models import Asset, Board, Project, Scene, Shot

CONFIG = Path(os.getenv("STUDIO_V10_CONFIG", Path(__file__).resolve().parents[2] / ".local/v10.json"))
PROFILE = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.is_file() else {}
BOARD_ID = PROFILE.get("board", "original-v10")
PROJECT_ID = PROFILE.get("project", "original")
DOCUMENTS = PROFILE.get(
    "documents",
    [
        ("导演本", "交付/导演分镜剧本.md"),
        ("逐镜表", "交付/逐镜制片表.csv"),
        ("补图表", "交付/补图队列.csv"),
        ("拍摄说明", "交付/使用说明.md"),
    ],
)


def import_board(db: Session, root: Path, board_id: str):
    root = root.resolve()
    data = json.loads((root / "制作/锁定数据.json").read_text(encoding="utf-8"))
    namespace = uuid5(NAMESPACE_URL, f"drama-studio/boards/{board_id}")
    assets = {}

    def register(relative, checksum=None):
        path = resolve_asset(root, relative)
        if checksum:
            with path.open("rb") as file:
                if file_digest(file, "sha256").hexdigest() != checksum:
                    raise ValueError(f"原图校验失败 {relative}")
        uid = uuid5(namespace, f"asset/{relative}")
        assets[uid] = Asset(id=uid, board_id=board_id, path=relative, checksum=checksum)
        return str(uid)

    frames = {}
    with (root / "交付/首尾帧清单.csv").open(encoding="utf-8-sig", newline="") as manifest:
        for row in csv.DictReader(manifest):
            code, side = row["镜号"], row["帧位"]
            frames.setdefault(code, {})[side] = {
                "original": register(row["路径"], row["SHA256"]),
                "thumbnail": register(f"审片/缩图/{code}_{side}.jpg"),
            }
    title = PROFILE.get("title") or data.get("title") or root.name
    settings = {
        "fps": 24,
        "defaultShot": PROFILE.get("defaultShot") or next((r["镜号"] for r in data["rows"]), ""),
        "sourceTitle": title,
        "pageTitle": PROFILE.get("pageTitle", title + " · 分镜室"),
        "documents": [
            {"label": label, "asset": register(path)} for label, path in DOCUMENTS if (root / path).is_file()
        ],
        "summary": data["summary"],
        "priority": data["priority"],
    }
    scenes = [Scene(board_id=board_id, code=k, position=i, info=s) for i, (k, s) in enumerate(data["scenes"].items())]
    shots = []
    for i, row in enumerate(data["rows"]):
        code = row["镜号"]
        if row["场"] not in data["scenes"]:
            raise ValueError(f"未知场次 {code}")
        source = code
        if row["首尾图"] == "复用原镜":
            source = PROFILE.get("reused", {}).get(code) or row.get("复用镜号")
            if not source:
                raise ValueError(f"请在 V10 配置的 reused 中指定 {code} 的原镜号")
        pair = frames.get(source)
        if row["首尾图"] != "待出图" and (not pair or set(pair) != {"S", "E"}):
            raise ValueError(f"缺少首尾帧 {code}")
        workflow = register(row["工作流"]) if row["工作流"] else None
        info = {**row, "工作流": workflow, "frames": pair, "source": source}
        shots.append(Shot(id=uuid5(namespace, f"shot/{code}"), board_id=board_id, code=code, position=i, info=info))

    summary = data["summary"]
    if (len(shots), len(frames) * 2, sum(bool(s.info["工作流"]) for s in shots)) != (
        summary["shots"],
        summary["pics"],
        summary["trial"],
    ):
        raise ValueError("锁定数据与交付清单不符")

    # Replace only this imported revision, inside the caller's transaction.
    if not db.get(Project, PROJECT_ID):
        db.add(Project(id=PROJECT_ID, title=title))
        db.flush()
    from sqlalchemy import select

    from .models import Episode, MediaVersion

    if db.get(Episode, board_id):
        raise ValueError("该编号属于可编辑分集，请更换版本编号")
    if db.scalar(
        select(MediaVersion.id)
        .join(Asset, Asset.id == MediaVersion.asset_id)
        .where(Asset.board_id == board_id)
        .limit(1)
    ):
        # Rebind a moved source directory only when every referenced asset is unchanged.
        stored = {a.id: (a.path, a.checksum) for a in db.scalars(select(Asset).where(Asset.board_id == board_id))}
        if stored != {a.id: (a.path, a.checksum) for a in assets.values()}:
            raise ValueError("此版已被工作稿引用，变更的素材请使用新版本编号")
        db.get(Board, board_id).root = str(root)
        return len(scenes), len(shots), len(assets)
    db.execute(delete(Board).where(Board.id == board_id))
    db.add(
        Board(
            id=board_id,
            project_id=PROJECT_ID,
            subtitle=PROFILE.get("subtitle", "V10"),
            root=str(root),
            settings=settings,
        )
    )
    db.flush()
    db.add_all([*scenes, *shots, *assets.values()])
    db.flush()
    return len(scenes), len(shots), len(assets)


def cover_codes(n):
    return {"banner": PROFILE.get("banner"), "cover": PROFILE.get("covers", {}).get(str(n))}


def seed_episodes(db: Session):
    """One editable draft per chapter. Reference the immutable source assets."""
    from uuid import uuid4

    from sqlalchemy import select

    from .episodes import new_episode
    from .models import Episode, MediaVersion

    source = db.get(Board, BOARD_ID)
    if not source or db.scalar(select(Episode).where(Episode.project_id == source.project_id).limit(1)):
        return
    drafts = {}
    scenes = set()
    for shot in db.scalars(select(Shot).where(Shot.board_id == source.id).order_by(Shot.position)):
        row = shot.info
        n = row["章"]
        if n not in drafts:
            drafts[n] = new_episode(db, source.project_id, n, row["章名"])
            draft = db.get(Board, drafts[n].board_id)
            draft.settings = {**draft.settings, **cover_codes(n)}
        key = drafts[n].board_id
        code = row["场"]
        if code not in scenes:
            ref = db.get(Scene, (source.id, code))
            db.add(Scene(board_id=key, code=code, position=ref.position, info=ref.info))
            scenes.add(code)
        copy = Shot(
            id=uuid4(), board_id=key, code=shot.code, position=shot.position, info={**row, "importedId": str(shot.id)}
        )
        db.add(copy)
        if row["frames"]:
            db.flush()
            for slot, frame in row["frames"].items():
                db.add(
                    MediaVersion(
                        shot_id=copy.id,
                        asset_id=frame["original"],
                        preview_id=frame["thumbnail"],
                        slot=slot,
                        number=1,
                        active=True,
                        name=f"{row['source']}_{slot}.png",
                        note="V10 · " + row["首尾图"],
                    )
                )


def seed_catalog(db):
    import re
    from uuid import uuid4

    from sqlalchemy import select

    from .models import Episode, Resource, ShotResource

    db.flush()
    source = db.get(Board, BOARD_ID)
    if not source or source.settings.get("catalogSeeded"):
        return
    root = Path(source.root)
    if not (root / "参考").is_dir():
        return

    def table(name):
        file = root / "交付" / name
        if not file.is_file():
            return []
        with file.open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    cast = {r["人物"]: r for r in table("角色与表演.csv")}
    checks = table("字版与道具核对.csv")
    refs = {
        path.stem.split("_")[0]: path
        for path in sorted((root / "参考").glob("*_*"))
        if path.suffix.lower() in (".png", ".jpg")
    }
    items = {}

    def add(code, kind, name, images, description="", continuity=""):
        photos = [
            {"id": str(uuid4()), "name": path.name, "board": source.id, "path": str(path.relative_to(root))}
            for path in images
            if path.is_file()
        ]
        items[code] = Resource(
            id=uuid4(),
            project_id=source.project_id,
            code=code,
            kind=kind,
            name=name,
            description=description,
            continuity=continuity,
            photos=photos,
        )

    for code, path in refs.items():
        _, name = path.stem.split("_", 1)
        if code.startswith("P"):
            role = cast.get(PROFILE.get("castAliases", {}).get(name, name), {})
            add(code, "人物", name, [path], role.get("声音", ""), role.get("表演与连续性", ""))
        elif code.startswith("L") or code == "R1":
            add(code, "场景", name, [path], "V10 空间参考" if code != "R1" else "旧片空间参考")
    for code, name in PROFILE.get("voiceRoles", {}).items():
        if name in cast and code not in items:
            add(code, "人物", name, [], cast[name]["声音"], cast[name]["表演与连续性"])
    props = {}
    aliases = PROFILE.get("propAliases", {})
    for i, (name, pattern, still, codes) in enumerate(PROFILE.get("props", []), 1):
        code = f"D{i:02}"
        requirements = [r for r in checks if aliases.get(r["项目"], r["项目"]) == name]
        files = [refs[k] for k in codes if k in refs]
        if still:
            files.insert(0, root / "审片" / "缩图" / (still + "_S.jpg"))
        add(
            code,
            "道具",
            name,
            files,
            "参考镜头 " + still if still else "V10 道具参考",
            "\n".join(r["镜号"] + " · " + r["画面要求"] for r in requirements),
        )
        props[code] = (pattern, codes, {r["镜号"] for r in requirements})
    db.add_all(items.values())
    db.flush()
    scenes = {s.code: s.info for s in db.scalars(select(Scene).where(Scene.board_id == source.id))}
    originals = {str(s.id): s.info for s in db.scalars(select(Shot).where(Shot.board_id == source.id))}
    for shot in db.scalars(
        select(Shot).join(Episode, Shot.board_id == Episode.board_id).where(Episode.project_id == source.project_id)
    ):
        row = originals.get(shot.info.get("importedId"))
        if not row:
            continue
        tokens = set(row["参考编号"].split())
        links = {code: "参考编号" for code in tokens if code in items}
        if not any(items[c].kind == "场景" for c in links):
            code = scenes[row["场"]].get("ref")
            if code in items:
                links[code] = "场次参考"
        for code, item in items.items():
            if item.kind == "人物" and row["角色"] == item.name:
                links.setdefault(code, "声音角色")
        text = " ".join(row[f] for f in ("首帧", "动作", "尾帧"))
        for code, (pattern, codes, ids) in props.items():
            if row["镜号"] in ids:
                links[code] = "道具核对表"
            elif tokens.intersection(codes):
                links[code] = "旧片参考"
            elif re.search(pattern, text):
                links[code] = "画面描述 · 待核"
        db.add_all(ShotResource(shot_id=shot.id, resource_id=items[k].id, basis=v) for k, v in links.items())
    source.settings = {**source.settings, "catalogSeeded": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--board", default=BOARD_ID)
    args = parser.parse_args()
    with Session(engine()) as db, db.begin():
        counts = import_board(db, args.root, args.board)
        if args.board == BOARD_ID:
            seed_episodes(db)
            seed_catalog(db)
    print("{} 场 / {} 镜 / {} 份素材".format(*counts))
