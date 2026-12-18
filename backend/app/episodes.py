"""Project library and episode timelines. Imported boards stay read-only."""

import os
import re
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from .models import Board, Episode, MediaVersion, Project, Scene, Shot


def media_dir():
    return Path(os.getenv("MEDIA_DIR", Path(__file__).resolve().parents[2] / ".local" / "media")).resolve()


def new_episode(db, project_id, number, title, **values):
    key = str(uuid4())
    db.add(
        Board(
            id=key,
            project_id=project_id,
            subtitle=title,
            root=str(media_dir() / key),
            settings={"fps": 24, "documents": []},
        )
    )
    db.flush()
    episode = Episode(board_id=key, project_id=project_id, number=number, **values)
    db.add(episode)
    db.flush()
    return episode


def stamp(n):
    n = max(n, 0)
    seconds, frame = divmod(n, 24)
    minutes, second = divmod(seconds, 60)
    hour, minute = divmod(minutes, 60)
    return f"{hour:02}:{minute:02}:{second:02}:{frame:02}"


def frame_count(tc):
    h, m, s, f = map(int, tc.split(":"))
    return ((h * 60 + m) * 60 + s) * 24 + f


def versions_for(db, keys, active=False, video_only=False, shot_ids=None):
    query = select(MediaVersion).join(Shot).where(Shot.board_id.in_(keys))
    if shot_ids is not None:
        query = query.where(Shot.id.in_(shot_ids))
    if video_only:
        query = query.where(MediaVersion.slot == "video", ~Shot.archived)
    if active:
        query = query.where(MediaVersion.active)
    result = defaultdict(list)
    for v in db.scalars(query.order_by(MediaVersion.number.desc())):
        result[v.shot_id].append(
            {
                "id": str(v.id),
                "asset": str(v.asset_id),
                "preview": str(v.preview_id or v.asset_id),
                **(
                    {
                        "duration_ms": v.duration_ms,
                        "input_check": v.input_check,
                        "has_origin": v.origin is not None,
                        "processing": v.processing or "排队中",
                        "poster": str(v.preview_id) if v.preview_id else None,
                        "renditions": v.renditions,
                    }
                    if v.slot == "video"
                    else {}
                ),
                "number": v.number,
                "slot": v.slot,
                "name": v.name,
                "note": v.note,
                "review": v.review,
                "replaces": str(v.replaces) if v.replaces else None,
                "created": v.created,
                "active": v.active,
            }
        )
    return result


def project_library(db):
    # Only fetch production counts and cover candidates, not shot prompts.
    originals = {}
    for pid, key in db.execute(
        select(Board.project_id, Board.id).outerjoin(Episode).where(Episode.board_id.is_(None)).order_by(Board.id)
    ):
        originals.setdefault(pid, key)
    by_project = defaultdict(list)
    stats = {}
    design = {}
    for ep, title, settings in db.execute(
        select(Episode, Board.subtitle, Board.settings).join(Board).order_by(Episode.number)
    ):
        design[ep.board_id] = settings
        item = {
            "id": ep.board_id,
            "number": ep.number,
            "title": title,
            "synopsis": ep.synopsis,
            "status": ep.status,
            "archived": ep.archived,
            "revision": ep.revision,
            "shots": 0,
            "pairs": 0,
            "videos": 0,
            "frames": 0,
            "cover": None,
            "banner": None,
            "scenes": 0,
        }
        by_project[ep.project_id].append(item)
        stats[ep.board_id] = item
    versions = versions_for(db, list(stats), True)
    seen = defaultdict(set)
    for key, uid, seconds, scene, code in db.execute(
        select(Shot.board_id, Shot.id, Shot.info["净帧"].as_integer(), Shot.info["场"].as_string(), Shot.code)
        .join(Episode, Shot.board_id == Episode.board_id)
        .where(~Shot.archived)
        .order_by(Shot.position)
    ):
        item = stats[key]
        seen[key].add(scene)
        item["scenes"] = len(seen[key])
        item["shots"] += 1
        if code == "B03" and design[key].get("demo_guide") == str(uid):
            item["demo_guide"] = True
        item["frames"] += seconds
        media = {v["slot"]: v for v in versions[uid]}
        item["pairs"] += int("S" in media and "E" in media)
        item["videos"] += int("video" in media)
        picture = media.get("S", {}).get("preview") or media.get("video", {}).get("poster")
        if picture and design[key].get("banner") == code:
            item["banner"] = picture
        if picture and (not item["cover"] or design[key].get("cover") == code):
            item["cover"] = picture
    from sqlalchemy import func

    from .models import Resource, Task

    tasks = defaultdict(int)
    finished = defaultdict(int)
    for pid, state, count in db.execute(
        select(Task.project_id, Task.status, func.count())
        .where(Task.status != "已取消")
        .group_by(Task.project_id, Task.status)
    ):
        tasks[pid] += count
        if state == "已完成":
            finished[pid] = count

    counts = dict(
        db.execute(
            select(Resource.project_id, func.count()).where(~Resource.archived).group_by(Resource.project_id)
        ).all()
    )
    reviews = defaultdict(lambda: defaultdict(int))
    for pid, status, count in db.execute(
        select(Episode.project_id, MediaVersion.review, func.count())
        .select_from(MediaVersion)
        .join(Shot, Shot.id == MediaVersion.shot_id)
        .join(Episode, Episode.board_id == Shot.board_id)
        .where(MediaVersion.slot == "video", ~Shot.archived, ~Episode.archived)
        .group_by(Episode.project_id, MediaVersion.review)
    ):
        reviews[pid][status] = count
    return [
        {
            "tasks": tasks[p.id],
            "finished": finished[p.id],
            "resources": counts.get(p.id, 0),
            "reviews": dict(reviews[p.id]),
            "id": p.id,
            "is_demo": p.is_demo,
            "title": p.title,
            "description": p.description,
            "revision": p.revision,
            "archived": p.archived,
            "episodes": by_project[p.id],
            "original": originals.get(p.id),
        }
        for p in db.scalars(select(Project).order_by(Project.title))
    ]


def timeline(db, board, ep):
    project = db.get(Project, ep.project_id)
    # New scenes are inserted together with their first shot. Read shots first to
    # avoid resolving a new shot against a stale scene index under READ COMMITTED.
    shots = list(db.scalars(select(Shot).where(Shot.board_id == board.id).order_by(Shot.position)))
    scenes = {
        s.code: dict(s.info, ids=[], count=0, secs=0)
        for s in db.scalars(select(Scene).where(Scene.board_id == board.id).order_by(Scene.position))
    }
    from .catalog import shot_resources

    linked = shot_resources(db, [board.id])
    versions = versions_for(db, [board.id])
    rows = []
    archived = []
    cursor = 0
    pictures = set()
    for shot in shots:
        if shot.archived:
            archived.append({"id": str(shot.id), "code": shot.code, "action": shot.info["动作"]})
            continue
        x = dict(
            shot.info,
            id=str(shot.id),
            shot_revision=shot.revision,
            versions=versions[shot.id],
            resources=linked[shot.id],
            章=ep.number,
            章名=board.subtitle,
        )
        scene = scenes[x["场"]]
        x["场名"] = scene["title"]
        start = stamp(cursor)
        delta = cursor - frame_count(x.get("全片入", "00:00:00:00"))
        x["对白区间"] = re.sub(
            r"\d+:\d+:\d+:\d+", lambda m, shift=delta: stamp(frame_count(m[0]) + shift), x["对白区间"]
        )
        cursor += x["净帧"]
        end = stamp(cursor)
        x.update(全片入=start, 全片出=end, 章内入=start, 章内出=end, 净秒=round(x["净帧"] / 24, 3))
        chosen = {v["slot"]: v for v in x["versions"] if v["active"]}
        pair = {k: {"original": v["asset"], "thumbnail": v["preview"]} for k, v in chosen.items() if k in ("S", "E")}
        x["frames"] = pair or None
        pictures.update(f["original"] for f in pair.values())
        if pair != shot.info.get("frames") and (pair or shot.info.get("frames")):
            x.update(
                首尾图="已选双帧" if len(pair) == 2 else "待补齐" if pair else "待出图", source=shot.code, 工作流=None
            )
        if len(pair) == 2:
            scene["ids"].append(shot.code)
        if not scene["count"]:
            scene["first"] = start
        scene.update(count=scene["count"] + 1, last=end, secs=round((cursor - frame_count(scene["first"])) / 24, 3))
        rows.append(x)

    return {
        "id": board.id,
        "title": project.title,
        "subtitle": f"第{ep.number}集 · {board.subtitle}",
        "pageTitle": f"{project.title} · {board.subtitle}",
        "fps": 24,
        "documents": [],
        "defaultShot": next((x["镜号"] for x in rows if x["frames"]), ""),
        "project": ep.project_id,
        "revision": ep.revision,
        "archived": ep.archived or project.archived,
        "removed": archived,
        "scenes": [s for s in scenes.values() if s["count"]],
        "allScenes": list(scenes.values()),
        "rows": rows,
        "summary": {"total": stamp(cursor), "pics": len(pictures), "trial": sum(bool(x["工作流"]) for x in rows)},
    }
