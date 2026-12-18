"""Read original media only. Render downloads from an issued manifest, never live shots."""

import csv
import errno
import io
import json
import re
from contextlib import contextmanager
from datetime import datetime
from email.utils import format_datetime
from fractions import Fraction
from hashlib import file_digest, sha256
from math import ceil
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID
from zipfile import ZipFile, ZipInfo

import av
from fastapi import HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select

from . import storage
from .library import resolve_asset
from .media import MOVIES, SOUNDS
from .models import Asset, Board, ReleaseSource
from .operations import cloud

SLOTS = ("video", "audio")
UNREADABLE = (HTTPException, OSError, ValueError, RuntimeError, IndexError, KeyError, TypeError, EOFError)


def encoded(data):
    # The manifest download is exactly the byte sequence used for the receipt digest.
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(data):
    return sha256(encoded(data)).hexdigest()


@contextmanager
def original(asset, root):
    if asset.retired:
        raise ValueError("retired")
    if asset.path.startswith("oss://"):
        cfg, key = cloud(asset.path)
        source = storage.ObjectReader(cfg, key, asset.byte_size, keep=True)
    else:
        source = resolve_asset(Path(root).resolve(), asset.path).open("rb")
    with source:
        yield source


def read_bytes(source, output=None):
    size = 0
    h = sha256()
    while chunk := source.read(1024 * 1024):
        h.update(chunk)
        size += len(chunk)
        if output is not None:
            output.write(chunk)
    return size, h.hexdigest()


def length(clip, stream):
    if stream.duration and stream.duration > 0 and stream.time_base:
        return ceil(stream.duration * Fraction(stream.time_base) * 1000)
    return ceil((clip.duration or 0) / 1000)


def inspect_original(asset, root, video):
    suffix = Path(asset.path).suffix.lower()
    fmt = (MOVIES if video else SOUNDS)[suffix]
    with original(asset, root) as source:
        size, checksum = read_bytes(source)
        if not size or (asset.checksum and checksum != asset.checksum) or (asset.byte_size and size != asset.byte_size):
            raise ValueError("original changed")
        source.seek(0)
        with av.open(source, mode="r", format=fmt, options={"protocol_whitelist": "pipe"}) as clip:
            stream = (clip.streams.video if video else clip.streams.audio)[0]
            info = {
                "asset_id": str(asset.id),
                "format": suffix[1:],
                "codec": stream.codec_context.name,
                "size": size,
                "sha256": checksum,
                "time_base": str(stream.time_base),
                "duration_ms": length(clip, stream),
                "audio_tracks": len(clip.streams.audio),
                "tracks": [
                    {
                        "codec": s.codec_context.name,
                        "sample_rate": s.codec_context.sample_rate,
                        "channels": s.codec_context.channels,
                        "duration_ms": length(clip, s),
                    }
                    for s in clip.streams.audio
                ],
            }
            if video:
                rate = Fraction(stream.average_rate or 0)
                if rate <= 0 or not stream.cctx.width or not stream.cctx.height:
                    raise ValueError("unknown frame rate or size")
                info.update(width=stream.cctx.width, height=stream.cctx.height, fps=str(rate))
            return info


def check_row(row, audio):
    video = row["video"]
    sidecar = row["audio"]
    duration = row["frames"] * 1000 / row["fps"]
    errors = row["errors"]
    if video:
        if video["duration_ms"] < int(duration):
            errors.append("视频时长不足净帧要求")
        # Express edits on the project timeline, retaining the source time base separately.
        row["source_out_exclusive"] = ceil(Fraction(video["fps"]) * row["frames"] / row["fps"])
    if sidecar and sidecar["duration_ms"] < int(duration):
        errors.append("独立音频时长不足")
    if not sidecar and audio == "separate":
        errors.append("缺少已采用的独立音频")
    elif not sidecar and video and audio == "required":
        if not video["tracks"]:
            errors.append("缺少原声音轨或独立音频")
        elif all(t["duration_ms"] < int(duration) for t in video["tracks"]):
            errors.append("原声音轨时长不足")


def files(rows):
    for row in rows:
        for slot in SLOTS:
            if entry := row[slot]:
                yield row, slot, entry


def delta(rows, base):
    """Use shot identity for edits, version identity for media, never codes or list offsets."""
    old = {r["shot_id"]: r for r in base}
    current = {r["shot_id"] for r in rows}
    added, changed, metadata, assets, edits = [], [], [], [], []
    for row in rows:
        prior = old.get(row["shot_id"])
        media = []
        for slot in SLOTS:
            before = prior[slot] if prior else None
            after = row[slot]
            if before != after:
                media.append(slot)
                if after:
                    assets.append(after["asset_id"])
        if not prior:
            added.append(row["code"])
        elif media:
            changed.append(row["code"])
        elif any(row[k] != prior[k] for k in ("code", "scene", "order", "frames", "fps")):
            metadata.append(row["code"])
        else:
            continue
        edits.append(
            {
                "shot_id": row["shot_id"],
                "before": prior["code"] if prior else None,
                "after": row["code"],
                "slots": media,
            }
        )
    removed = [r for sid, r in old.items() if sid not in current]
    return {
        "added": added,
        "removed": [r["code"] for r in removed],
        "removed_ids": [r["shot_id"] for r in removed],
        "changed": changed,
        "metadata": metadata,
        "unchanged": len(rows) - len(added) - len(changed) - len(metadata),
        "files": list(dict.fromkeys(assets)),
        "edits": edits,
    }


def csv_manifest(data):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    columns = ["project_id", "board", "code", "signer", "issued"]
    row_fields = [
        "order",
        "scene",
        "code",
        "shot_id",
        "frames",
        "fps",
        "in_frame",
        "out_exclusive",
        "timeline_in",
        "timeline_out_exclusive",
    ]
    file_fields = [
        "filename",
        "version_id",
        "number",
        "asset_id",
        "format",
        "codec",
        "duration_ms",
        "width",
        "height",
        "fps",
        "time_base",
        "audio_tracks",
        "size",
        "sha256",
    ]
    writer.writerow(
        [
            "project_id",
            "episode_id",
            "release",
            "signer",
            "issued",
            *row_fields,
            "slot",
            "source_out_exclusive",
            *["source_" + k for k in file_fields],
        ]
    )
    for row, slot, entry in files(data["rows"]):
        values = [
            *(data[k] for k in columns),
            *(row[k] for k in row_fields),
            slot,
            row["source_out_exclusive"] if slot == "video" else "",
            *(entry.get(k, "") for k in file_fields),
        ]
        # Do not let a user-controlled name or imported code become a spreadsheet formula.
        writer.writerow(
            ["'" + v if isinstance(v, str) and re.match(r"^[\s\x00-\x1f]*[=+@-]", v) else v for v in values]
        )
    return buf.getvalue().encode("utf-8-sig")


def sources(db, release):
    return {
        str(a.id): (a, root)
        for a, root in db.execute(
            select(Asset, Board.root)
            .join(Board)
            .join(ReleaseSource, ReleaseSource.asset_id == Asset.id)
            .where(ReleaseSource.release_id == release.id, Board.project_id == release.project_id)
        )
    }


def copy_verified(pool, entry, out=None):
    try:
        asset, root = pool[entry["asset_id"]]
        with original(asset, root) as source:
            return read_bytes(source, out) == (entry["size"], entry["sha256"])
    except UNREADABLE as exc:
        if out is not None and isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT):
            raise
        return False


def verify_files(db, release):
    if digest(release.manifest) != release.digest:
        return ["签发清单摘要不一致"]
    pool = sources(db, release)
    checked = {}
    errors = []
    for row, slot, entry in files(release.manifest["rows"]):
        key = (entry["asset_id"], entry["sha256"], entry["size"])
        if key not in checked:
            checked[key] = copy_verified(pool, entry)
        if not checked[key]:
            error = "视频原件校验失败" if slot == "video" else "音频原件校验失败"
            errors.append(row["code"] + " · " + error)
    return errors


class Download(FileResponse):
    """Give Starlette a seekable, verified snapshot including for Range requests."""

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            Path(self.path).unlink(missing_ok=True)


def download(db, release, asset_id: UUID | None = None, changes_only=False):
    data = release.manifest
    if digest(data) != release.digest:
        raise HTTPException(409, "签发清单摘要不一致")
    pool = sources(db, release)
    entries = {f["asset_id"]: f for _, _, f in files(data["rows"])}
    if asset_id and str(asset_id) not in entries:
        raise HTTPException(404, "原件不属于该批次")
    if changes_only and not data["base_id"]:
        raise HTTPException(409, "请先指定差量基准")
    # Keep a bounded memory footprint and never return partial, unverified bytes.
    path = None
    try:
        with NamedTemporaryFile(prefix="studio-release-", delete=False) as tmp:
            path = Path(tmp.name)
            if asset_id:
                entry = entries[str(asset_id)]
                name = entry["filename"]
                mime = "application/octet-stream"
                etag = entry["sha256"]
                if not copy_verified(pool, entry, tmp):
                    raise HTTPException(409, "原件校验失败，请重新核验交付批次")
            else:
                name = data["code"] + ("-delta.zip" if changes_only else ".zip")
                mime = "application/zip"
                with ZipFile(tmp, "w", allowZip64=True) as archive:
                    # Use the same constant ZIP timestamp as archive.open for reproducible downloads.
                    archive.writestr(ZipInfo("manifest.json"), encoded(data))
                    archive.writestr(ZipInfo("manifest.csv"), csv_manifest(data))
                    archive.writestr(ZipInfo("manifest.sha256"), release.digest + "  manifest.json\n")
                    if data["base_id"]:
                        archive.writestr(ZipInfo("delta.json"), encoded(data["delta"]))
                    for key in data["delta"]["files"] if changes_only else entries:
                        entry = entries[key]
                        with archive.open(entry["filename"], "w", force_zip64=True) as out:
                            if not copy_verified(pool, entry, out):
                                raise HTTPException(409, "原件校验失败，请重新核验交付批次")
                # ZIP headers are finalized on close. Temporary file mtimes differ
                # between requests and cannot validate a resumed If-Range download.
                tmp.seek(0)
                etag = file_digest(tmp, "sha256").hexdigest()
        headers = {
            "Content-Encoding": "identity",
            "ETag": f'"{etag}"',
            "Last-Modified": format_datetime(datetime.fromisoformat(data["issued"]), usegmt=True),
        }
        return Download(tmp.name, media_type=mime, filename=name, headers=headers)
    except BaseException as exc:
        if path:
            path.unlink(missing_ok=True)
        if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT):
            raise HTTPException(507, "服务器临时空间不足，请联系管理员") from exc
        raise
