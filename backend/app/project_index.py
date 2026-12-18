"""Project-wide views of working shots and original files, without loading media bytes."""

from collections import defaultdict
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from .access import Database
from .catalog import project_for
from .models import Asset, Board, Episode, MediaVersion, ProductionFile, Resource, Scene, Shot, ShotResource

router = APIRouter(prefix="/api/v1/projects/{key}")


def _scope(db, key):
    project = project_for(db, key)
    rows = db.execute(
        select(Board.id, Episode.number, Board.subtitle)
        .join(Episode, Episode.board_id == Board.id)
        .where(Board.project_id == key, Episode.project_id == key, ~Episode.archived)
        .order_by(Episode.number)
    )
    episodes = [{"id": bid, "number": n, "title": title} for bid, n, title in rows]
    return {"title": project.title, "archived": project.archived, "episodes": episodes}


def _working_shots(boards, *columns):
    # Only working copies belong to the cut. A frozen import can contain the same shots.
    return (
        select(Shot.id, Shot.board_id, Shot.code, *columns)
        .select_from(Shot)
        .join(Episode, Episode.board_id == Shot.board_id)
        .where(Shot.board_id.in_(boards), ~Shot.archived)
        .order_by(Episode.number, Shot.position, Shot.id)
    )


def _versions(db, key, boards):
    # Versions may reference an immutable original on another board of this project.
    # Do not enumerate the asset table itself: it also contains generated renditions.
    preview = aliased(Asset)
    owned = select(Board.id).where(Board.project_id == key)
    return db.execute(
        _working_shots(
            boards,
            MediaVersion.id.label("version"),
            MediaVersion.slot,
            MediaVersion.number,
            MediaVersion.name,
            MediaVersion.active,
            MediaVersion.review,
            Asset.id.label("asset"),
            Asset.byte_size,
            preview.id.label("preview"),
        )
        .join(MediaVersion, MediaVersion.shot_id == Shot.id)
        .join(Asset, Asset.id == MediaVersion.asset_id)
        .where(Asset.board_id.in_(owned), ~Asset.retired)
        .outerjoin(preview, (preview.id == MediaVersion.preview_id) & preview.board_id.in_(owned) & ~preview.retired)
        .order_by(MediaVersion.number.desc(), MediaVersion.slot)
    )


def _asset(uid):
    return f"/api/v1/assets/{uid}" if uid else None


@router.get("/overview")
def overview(key: str, db: Database):
    scope = _scope(db, key)
    boards = [e["id"] for e in scope["episodes"]]
    scene = Shot.info["场"].as_string()
    rows = db.execute(
        _working_shots(
            boards,
            scene,
            Scene.info["title"].as_string(),
            func.left(Shot.info["动作"].as_string(), 240),
            func.left(Shot.info["台词"].as_string(), 240),
            func.left(Shot.info["角色"].as_string(), 120),
            Shot.info["净帧"].as_integer(),
        ).outerjoin(Scene, (Scene.board_id == Shot.board_id) & (Scene.code == scene))
    )
    shots = {
        uid: {
            "id": uid,
            "board": bid,
            "code": code,
            "scene": sc,
            "sceneTitle": title or "",
            "action": action or "",
            "dialogue": line or "",
            "role": role or "",
            "frames": frames,
            "start": None,
            "end": None,
            "poster": None,
            "videos": 0,
            "audios": 0,
            "versions": 0,
            "review": None,
            "adopted": False,
            "extras": 0,
        }
        for uid, bid, code, sc, title, action, line, role, frames in rows
    }
    for v in _versions(db, key, boards):
        shot = shots.get(v.id)
        if shot is None:
            continue  # A new shot may have committed between the two reads.
        shot["versions"] += 1
        if v.slot == "video":
            # Review status follows the newest submission, even if a previous take is selected.
            if not shot["videos"]:
                shot["review"] = v.review
            shot["videos"] += 1
            shot["adopted"] |= v.active
            if v.preview and (v.active or not shot["poster"]):
                shot["poster"] = _asset(v.preview)
        elif v.slot == "audio":
            shot["audios"] += 1
        elif v.active:
            shot["start" if v.slot == "S" else "end"] = _asset(v.preview or v.asset)
    extras = db.execute(
        select(ProductionFile.shot_id, ProductionFile.board_id, func.count())
        .where(ProductionFile.project_id == key, ProductionFile.shot_id.is_not(None))
        .group_by(ProductionFile.shot_id, ProductionFile.board_id)
    )
    for uid, board, count in extras:
        if uid in shots and (board is None or board == shots[uid]["board"]):
            shots[uid]["extras"] += count
    return {**scope, "shots": list(shots.values())}


def _item(uid, source, kind, name, size, url, *, links=(), **fields):
    item = {
        "id": uid,
        "source": source,
        "kind": kind,
        "name": name.replace("\\", "/").rsplit("/", 1)[-1],
        "size": size,
        "url": url,
        "preview": url if kind == "image" else None,
        "resource": None,
        "label": "",
        "slot": None,
        "number": None,
        "active": None,
        "review": None,
        "board": None,
        "shot": None,
        "code": None,
    }
    if len(links) == 1:
        shot = links[0]
        item.update(board=shot["board"], shot=shot["id"], code=shot["code"])
    elif links:
        item["shots"] = [s["id"] for s in links]
    return {**item, **fields}


def _version_items(db, key, boards, shots):
    for v in _versions(db, key, boards):
        if v.id not in shots:
            continue
        image = v.slot in ("S", "E")
        yield _item(
            v.version,
            "version",
            "image" if image else v.slot,
            v.name,
            v.byte_size,
            _asset(v.asset),
            links=[shots[v.id]],
            slot=v.slot,
            number=v.number,
            active=v.active,
            review=v.review,
            preview=_asset(v.preview or v.asset) if image else _asset(v.preview) if v.slot == "video" else None,
        )


def _file_id(value):
    # Old imports can have missing/dangling JSON pointers instead of foreign keys.
    if not value:
        return None
    try:
        return str(UUID(str(value)))
    except ValueError:
        return None


def _reference_items(db, key, boards, shots):
    links = defaultdict(list)
    for row in db.execute(_working_shots(boards, ShotResource.resource_id).join(ShotResource)):
        if row.id in shots:
            links[row.resource_id].append(shots[row.id])
    owned = set(db.scalars(select(Board.id).where(Board.project_id == key)))
    resources = db.execute(
        select(Resource.id, Resource.name, Resource.code, Resource.photos)
        .where(Resource.project_id == key, ~Resource.archived)
        .order_by(Resource.code)
    )
    for rid, name, code, photos in resources:
        for photo in photos:
            pid = _file_id(photo.get("id"))
            if not pid or (photo.get("board") and photo["board"] not in owned):
                continue
            url = f"/api/v1/resources/{rid}/photos/{pid}"
            yield _item(
                f"reference:{rid}:{pid}",
                "reference",
                "image",
                photo["name"],
                photo.get("size"),
                url,
                links=links[rid],
                code=code,
                label=name,
                resource=rid,
                preview=url + "?thumb=true",
            )


def _original_items(db, key, drafts, workflows):
    # A renamed shot still points to its original by UUID. Never match a code
    # (two episodes or two imports can intentionally reuse the same code).
    originals = dict(
        db.execute(
            select(Board.id, Board.settings["documents"])
            .outerjoin(Episode, Episode.board_id == Board.id)
            .where(Board.project_id == key, Episode.board_id.is_(None))
        ).all()
    )
    documents = {
        aid: doc.get("label", "")
        for docs in originals.values()
        for doc in docs or []
        if (aid := _file_id(doc.get("asset")))
    }
    workflow = Shot.info["工作流"].as_string()
    for uid, asset in db.execute(select(Shot.id, workflow).where(Shot.board_id.in_(originals), workflow.is_not(None))):
        if aid := _file_id(asset):
            workflows[aid].update(drafts[str(uid)])
    ids = set(documents) | set(workflows)
    if not ids:
        return
    files = db.execute(
        select(Asset.id, Asset.path, Asset.byte_size)
        .join(Board, Board.id == Asset.board_id)
        .where(Board.project_id == key, ~Asset.retired, Asset.id.in_(ids))
        .order_by(Asset.path, Asset.id)
    )
    for uid, path, size in files:
        aid = str(uid)
        yield _item(
            f"original:{uid}",
            "original",
            "document" if aid in documents else "workflow",
            path.partition("?")[0] if "://" in path else path,
            size,
            _asset(uid),
            label=documents.get(aid, ""),
            links=list(workflows[aid].values()),
        )


def _supplements(db, key, boards, shots):
    files = db.execute(
        select(
            ProductionFile.id,
            ProductionFile.shot_id,
            ProductionFile.board_id,
            ProductionFile.kind,
            ProductionFile.name,
            ProductionFile.label,
            ProductionFile.byte_size,
        )
        .where(ProductionFile.project_id == key)
        .order_by(ProductionFile.created.desc(), ProductionFile.id)
    )
    for uid, sid, board, kind, name, label, size in files:
        if board is not None and board not in boards:
            continue
        shot = shots.get(sid)
        if sid is not None and (not shot or (board is not None and board != shot["board"])):
            continue
        url = f"/api/v1/projects/{quote(key, safe='')}/materials/{uid}/file"
        yield _item(
            f"supplement:{uid}",
            "supplement",
            kind,
            name,
            size,
            url,
            board=shot["board"] if shot else board,
            shot=sid,
            code=shot["code"] if shot else None,
            label=label,
        )


@router.get("/materials")
def materials(key: str, db: Database):
    scope = _scope(db, key)
    boards = {e["id"] for e in scope["episodes"]}
    shots = {}
    drafts = defaultdict(dict)
    workflows = defaultdict(dict)
    rows = db.execute(_working_shots(boards, Shot.info["importedId"].as_string(), Shot.info["工作流"].as_string()))
    for uid, board, code, original, workflow in rows:
        shot = shots[uid] = {"id": uid, "board": board, "code": code}
        if original:
            drafts[original][uid] = shot
        if aid := _file_id(workflow):
            workflows[aid][uid] = shot
    items = [
        *_version_items(db, key, boards, shots),
        *_reference_items(db, key, boards, shots),
        *_original_items(db, key, drafts, workflows),
        *_supplements(db, key, boards, shots),
    ]
    return {**scope, "shots": list(shots.values()), "items": items}
