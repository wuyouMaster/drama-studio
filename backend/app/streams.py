"""Authenticated VOD playlists. Each variant reuses one seekable fragmented MP4."""

import math
import re
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response

from .access import Database
from .models import Asset
from .playback import lookup

router = APIRouter(prefix="/api/v1/versions")


def rates(playlist):
    entries = re.findall(r"#EXTINF:([\d.]+),\s*#EXT-X-BYTERANGE:(\d+)@", playlist)
    if not entries or "#EXT-X-ENDLIST" not in playlist:
        raise ValueError("Invalid VOD playlist")
    samples = [(float(d), int(n) * 8) for d, n in entries if float(d) > 0]
    avg = math.ceil(sum(n for _, n in samples) / sum(d for d, _ in samples))
    threshold = min(1, max(x for x, _ in samples))
    peak = math.ceil(max(n / d for d, n in samples if d >= threshold))
    return {"bandwidth": max(avg, peak), "average": avg}


def playlist(content):
    return Response(content, media_type="application/vnd.apple.mpegurl", headers={"Cache-Control": "private, no-store"})


@router.get("/{uid}/hls/master.m3u8")
def master(uid: UUID, db: Database):
    item, _ = lookup(db, uid)
    lines = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS"]
    for level in item.renditions:
        if not level.get("bandwidth"):
            continue
        lines.extend(
            [
                f"#EXT-X-STREAM-INF:BANDWIDTH={level['bandwidth']},AVERAGE-BANDWIDTH={level['average']},RESOLUTION={level['width']}x{level['height']}",
                level["asset"] + ".m3u8",
            ]
        )
    if len(lines) == 3:
        raise HTTPException(404, "此版本尚未生成 HLS")
    return playlist("\n".join(lines) + "\n")


@router.get("/{uid}/hls/{asset}.m3u8")
def variant(uid: UUID, asset: UUID, db: Database):
    item, _ = lookup(db, uid)
    if not any(r["asset"] == str(asset) for r in item.renditions):
        raise HTTPException(404, "播放档位不存在")
    record = db.get(Asset, asset)
    if not record or not record.playlist or record.retired:
        raise HTTPException(404, "播放清单不可用")
    return playlist(record.playlist)
