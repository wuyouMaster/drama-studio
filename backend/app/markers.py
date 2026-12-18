"""Export one take's timed review history. All positions are in the original's clock."""

import csv
import json
import os
import re
from dataclasses import dataclass
from fractions import Fraction
from io import StringIO
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import UUID

import av
from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import select

from .access import WORK, Database, require
from .media import MOVIES
from .models import Asset, Board, Episode, MediaVersion, Project, ReviewEvent, Shot
from .release_files import UNREADABLE, original

router = APIRouter(prefix="/api/v1")
DROP = {Fraction(30000, 1001): 2, Fraction(60000, 1001): 4}
UNSTABLE = "可变帧率或时间戳不稳定，仅可导出毫秒 CSV。"
BAD_TC = "请核对起始时码、帧号和丢帧规则。"
NO_MARKS = "此版本暂无带时间的审核记录。"
MISSING = "无法读取原片，请检查素材和存储连接。"


@dataclass(frozen=True)
class Clock:
    rate: Fraction | None
    count: int = 0
    embedded: str = ""


def inspect_clock(source, fmt):
    # Average rate alone is not evidence of a constant cadence. Sort presentation
    # timestamps to handle B frames, without decoding a full-length original.
    with av.open(source, format=fmt, options={"protocol_whitelist": "pipe"}) as clip:
        stream = clip.streams.video[0]
        tb = Fraction(stream.time_base)
        tag = stream.metadata.get("timecode") or clip.metadata.get("timecode", "")
        pts = []
        for packet in clip.demux(stream):
            if not packet.size:
                continue
            if packet.pts is None or len(pts) >= 1_000_000:
                return Clock(None)
            pts.append(packet.pts)
        if not tb or len(pts) < 2 or (stream.frames and stream.frames != len(pts)):
            return Clock(None)
        pts.sort()
        if clip.start_time is not None and abs(pts[0] * tb - Fraction(clip.start_time, 1_000_000)) > tb:
            return Clock(None)
        for rate in (stream.average_rate, stream.base_rate):
            if not rate or not (1 <= rate <= 99) or (rate.denominator != 1 and rate.denominator != 1001):
                continue
            rate = Fraction(rate)
            step = 1 / (rate * tb)
            # Quantization can alternate packet intervals by a tick, notably in WebM.
            if any(
                n and (p <= pts[n - 1] or abs((p - pts[0]) * step.denominator - n * step.numerator) >= step.denominator)
                for n, p in enumerate(pts)
            ):
                continue
            if stream.duration and abs(stream.duration - len(pts) * step) >= 1:
                continue
            return Clock(rate, len(pts), tag)
    return Clock(None)


# A modal preview and subsequent exports of the same file should pay for
# demuxing once. Check local file identity or OSS ETag on every authorized read.
_clocks: dict[tuple, Clock] = {}
_lock = Lock()


def timing(asset, root):
    try:
        with original(asset, root) as src:
            if hasattr(src, "etag"):
                identity = (asset.id, src.etag)
            else:
                stat = os.fstat(src.fileno())
                identity = (asset.id, stat.st_ino, stat.st_mtime_ns, stat.st_size, stat.st_ctime_ns)
                if asset.byte_size and asset.byte_size != stat.st_size:
                    raise ValueError("original changed")
            with _lock:
                if identity in _clocks:
                    return _clocks[identity]
            clock = inspect_clock(src, MOVIES[Path(asset.path).suffix.lower()])
            with _lock:
                if len(_clocks) >= 128:
                    _clocks.pop(next(iter(_clocks)))
                _clocks[identity] = clock
            return clock
    except UNREADABLE as exc:
        raise HTTPException(409, MISSING) from exc


def parse_tc(text, rate):
    match = re.fullmatch(r"([0-9]{2}):([0-9]{2}):([0-9]{2})([:;])([0-9]{2})", text)
    if not match:
        raise ValueError
    h, m, s, f = map(int, match.group(1, 2, 3, 5))
    nominal = round(rate)
    if h >= 24 or m >= 60 or s >= 60 or f >= nominal:
        raise ValueError
    drop = 0
    if match[4] == ";":
        drop = DROP.get(rate)
        if not drop or (m % 10 and s == 0 and f < drop):
            raise ValueError
    minutes = h * 60 + m
    return ((minutes * 60 + s) * nominal + f - drop * (minutes - minutes // 10)), drop


def timecode(frames, rate, drop):
    nominal = round(rate)
    if drop:
        # Every tenth minute keeps all its labels. No media frames are removed.
        short = nominal * 60 - drop
        tens, rem = divmod(frames, 10 * short + drop)
        frames += drop * (9 * tens + max(rem - drop, 0) // short)
    seconds, f = divmod(frames, nominal)
    return f"{seconds // 3600 % 24:02}:{seconds // 60 % 60:02}:{seconds % 60:02}{';' if drop else ':'}{f:02}"


def csv_bytes(rows):
    out = StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(rows[0].keys())
    for row in rows:
        writer.writerow(
            ["'" + v if isinstance(v, str) and re.match(r"^[\s\x00-\x1f]*[=+@-]", v) else v for v in row.values()]
        )
    return out.getvalue().encode("utf-8-sig")


def otio_bytes(rows, clock, offset):
    # Clip markers use *source* coordinates. The timeline starts at the same
    # timecode but the clip itself is placed at track position zero.
    def time(value):
        return {"OTIO_SCHEMA": "RationalTime.1", "rate": float(clock.rate), "value": value}

    def span(start, duration):
        return {"OTIO_SCHEMA": "TimeRange.1", "start_time": time(start), "duration": time(duration)}

    marks = [
        {
            "OTIO_SCHEMA": "Marker.2",
            "name": r["message"] or r["action"],
            "color": "RED" if r["priority"] == "紧急" else "GREEN",
            "comment": f"{r['category']} · {r['reviewer']}",
            "marked_range": span(offset + r["frame"], 1),
            "metadata": {"DramaStudio": r},
        }
        for r in rows
    ]
    row = rows[0]
    name = f"{row['code']} V{row['version']}"
    source = span(offset, clock.count)
    media = {"OTIO_SCHEMA": "ExternalReference.1", "target_url": row["media"], "available_range": source}
    clip = {
        "OTIO_SCHEMA": "Clip.2",
        "source_range": source,
        "name": name,
        "markers": marks,
        "media_references": {"DEFAULT_MEDIA": media},
        "active_media_reference_key": "DEFAULT_MEDIA",
    }
    track = {"OTIO_SCHEMA": "Track.1", "kind": "Video", "children": [clip]}
    timeline = {
        "OTIO_SCHEMA": "Timeline.1",
        "name": name,
        "global_start_time": time(offset),
        "tracks": {"OTIO_SCHEMA": "Stack.1", "children": [track]},
    }
    return json.dumps(timeline, ensure_ascii=False, indent=2).encode()


@router.get("/versions/{uid}/markers", tags=["剪辑标记"])
def markers(
    uid: UUID,
    db: Database,
    format: Literal["preview", "csv", "otio"] = "preview",
    start: str = Query("", max_length=11),
    through: int | None = Query(None, ge=1, le=2147483647),
):
    """Export timed events of one authorized take, including a source-clock preview."""
    pair = db.execute(
        select(MediaVersion, Shot, Board, Asset)
        .join(Shot, MediaVersion.shot_id == Shot.id)
        .join(Board, Shot.board_id == Board.id)
        .join(Asset, MediaVersion.asset_id == Asset.id)
        .join(Episode, Episode.board_id == Board.id)
        .join(Project, Project.id == Board.project_id)
        .where(
            MediaVersion.id == uid,
            MediaVersion.slot == "video",
            Asset.board_id == Board.id,
            ~Project.archived,
            ~Episode.archived,
            ~Shot.archived,
        )
    ).first()
    if not pair:
        raise HTTPException(404, "视频版本不存在")
    take, shot, board, asset = pair
    require(db, board.project_id, WORK)
    q = select(ReviewEvent).where(ReviewEvent.version_id == uid, ReviewEvent.time_ms.is_not(None))
    if through is not None:
        q = q.where(ReviewEvent.id <= through)
    events = db.scalars(q.order_by(ReviewEvent.time_ms, ReviewEvent.id)).all()
    if not events:
        if format == "preview":
            return {"count": 0}
        raise HTTPException(409, NO_MARKS)
    clock = timing(asset, board.root)
    rate = clock.rate
    tc = start or clock.embedded or "00:00:00:00"
    offset = drop = 0
    warning = UNSTABLE
    if rate:
        try:
            offset, drop = parse_tc(tc, rate)
            warning = "" if events[-1].time_ms * rate < 1000 * clock.count else UNSTABLE
        except ValueError:
            warning = BAD_TC
    if (format == "otio" or start) and warning:
        raise HTTPException(422, warning)
    media = f"video-{asset.id}{Path(asset.path).suffix.lower()}"
    rows = []
    for ev in events:
        frame = None
        if not warning:
            # Nearest source frame, clamped at the last displayed frame.
            frame = min(clock.count - 1, int(Fraction(ev.time_ms, 1000) * rate + Fraction(1, 2)))
        rows.append(
            {
                "code": shot.code,
                "version": take.number,
                "shot_id": str(shot.id),
                "version_id": str(uid),
                "media": media,
                "event_id": ev.id,
                "time_ms": ev.time_ms,
                "frame": frame,
                "source_tc": timecode(offset + frame, rate, drop) if frame is not None else "",
                "start_tc": tc if not warning else "",
                "fps": str(rate) if rate else "",
                "mode": "ms" if warning else ("DF" if drop else "NDF"),
                "action": ev.action,
                "category": ev.category,
                "reviewer": ev.reviewer,
                "priority": ev.priority,
                "message": ev.message,
            }
        )
    if format == "preview":
        return {
            "count": len(rows),
            "through": max(e.id for e in events),
            "fps": str(rate) if rate else "",
            "frames": clock.count,
            "embedded": clock.embedded,
            "media": media,
            "warning": warning,
            "start": tc if not warning else "",
            "samples": [rows[i] for i in sorted({0, len(rows) // 2, len(rows) - 1})],
        }
    content = csv_bytes(rows) if format == "csv" else otio_bytes(rows, clock, offset)
    return Response(
        content,
        media_type="text/csv" if format == "csv" else "application/json",
        headers={"Content-Disposition": f'attachment; filename="markers-{uid}-V{take.number}.{format}"'},
    )
