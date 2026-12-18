"""E05. Real encoded frame stamps, source timecode and per-take access control.

Set STUDIO_TEST_OTIO=yes with OpenTimelineIO installed for an independent import.
STUDIO_TEST_OTIOVIEW=yes also checks rendered marker positions in OTIOView.
"""

import csv
import os
import subprocess
from fractions import Fraction
from io import StringIO

import av
import pytest
from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image, ImageDraw
from test_assignments import member, upload

from app.markers import parse_tc, timecode

pytest_plugins = ["test_library"]


def slate(path, rate, start):
    args = [
        get_ffmpeg_exe(),
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-s",
        "160x90",
        "-r",
        rate,
        "-pix_fmt",
        "rgb24",
        "-i",
        "-",
    ]
    if start:
        args += ["-timecode", start]
    else:
        # Same number of pictures, doubled frame interval in the second half.
        args += ["-vf", "setpts='if(lt(N,45),N,2*N-45)'", "-fps_mode", "vfr"]
    args += ["-threads", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as encoder:
        for n in range(90):
            image = Image.new("RGB", (160, 90), "#17211e")
            draw = ImageDraw.Draw(image)
            draw.text((18, 18), f"{rate}   {n:03}", fill="white")
            for bit in range(7):
                x = 10 + 20 * bit
                draw.rectangle((x, 48, x + 15, 65), fill="white" if n & (1 << bit) else "black")
            encoder.stdin.write(image.tobytes())
        encoder.stdin.close()
        assert encoder.wait(timeout=10) == 0
    return path.read_bytes()


def import_timeline(file, frames, stamps, rate):
    import opentimelineio as otio

    timeline = otio.adapters.read_from_file(str(file))
    (clip,) = timeline.find_clips()
    assert timeline.global_start_time == clip.source_range.start_time
    assert clip.duration().value == 90
    assert round(clip.duration().rate, 7) == round(float(rate), 7)
    assert (file.parent / clip.media_reference.target_url).is_file()
    locations = [clip.transformed_time(mark.marked_range.start_time, timeline.tracks).value for mark in clip.markers]
    assert locations == frames
    assert [mark.marked_range.start_time.to_timecode(float(rate), ";" in stamps[0]) for mark in clip.markers] == stamps
    if os.getenv("STUDIO_TEST_OTIOVIEW") == "yes":
        from otioview.console import Main
        from otioview.track_widgets import TIME_MULTIPLIER, Marker
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        window = Main({}, {}, None, {})
        try:
            window.load(str(file))
            window.show()
            app.processEvents()
            scene = window.timeline_widget.currentWidget().scene()
            marks = sorted([m for m in scene.items() if isinstance(m, Marker)], key=lambda m: m.x())
            assert [round(m.x() / TIME_MULTIPLIER * float(rate), 6) for m in marks] == frames
            assert [m.item.name for m in marks] == [f"帧 {n}" for n in frames]
            assert not window.grab().isNull()
            print("OTIOView", str(rate), "fps", frames, "at", stamps)
        finally:
            window.close()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("fps", "tc"),
    [
        ("24", "10:11:59:23"),
        ("25", "01:00:59:24"),
        ("30000/1001", "01:00:59;29"),
        ("30000/1001", "01:00:59:29"),
        ("24", None),
    ],
)
async def test_timed_take_export(production, tmp_path, fps, tc):
    admin, _, _, (a, _) = production
    video = slate(tmp_path / "encoded.mp4", fps, tc)
    url = a + "/versions"
    data = await admin.post(url + "?slot=video&revision=3", files={"file": ("slate.mp4", video)})
    version = data.raise_for_status().json()["version"]
    route = f"/api/v1/versions/{version}/markers"
    rate = Fraction(fps)
    frames = [0, 45, 89]
    for n in reversed(frames):
        response = await admin.post(
            url + f"/{version}/reviews?revision=4",
            json={"action": "意见", "message": f"帧 {n}", "time_ms": round(n * 1000 / rate)},
        )
        response.raise_for_status()
    preview = (await admin.get(route)).raise_for_status().json()
    assert preview["count"] == 3
    spreadsheet = (await admin.get(route, params={"format": "csv"})).raise_for_status()
    rows = list(csv.DictReader(StringIO(spreadsheet.content.decode("utf-8-sig"))))
    assert len(rows) == 3 and all(row["version_id"] == version for row in rows)
    assert [int(row["time_ms"]) for row in rows] == [round(n * 1000 / rate) for n in frames]
    timeline = await admin.get(route, params={"format": "otio"})
    if not tc:
        assert preview["warning"] and all(not r["source_tc"] and not r["frame"] and r["mode"] == "ms" for r in rows)
        assert timeline.status_code == 422
        assert (await admin.get(route, params={"format": "otio", "start": "00:00:00:00"})).status_code == 422
        return
    assert preview["start"] == tc and preview["embedded"] == tc and preview["fps"] == fps
    assert [int(row["frame"]) for row in rows] == frames
    assert rows[0]["source_tc"] == tc
    if ";" in tc:
        assert rows[1]["source_tc"] == "01:01:01;16"
        assert (await admin.get(route, params={"start": "00:01:00;00"})).status_code == 422
    elif fps == "30000/1001":
        assert rows[1]["source_tc"] == "01:01:01:14"
    custom = (await admin.get(route, params={"start": "12:00:00:00"})).raise_for_status().json()
    assert custom["samples"][0]["source_tc"] == "12:00:00:00"
    parsed = timeline.raise_for_status().json()
    clip = parsed["tracks"]["children"][0]["children"][0]
    zero = clip["source_range"]["start_time"]["value"]
    positions = [m["marked_range"]["start_time"]["value"] - zero for m in clip["markers"]]
    assert positions == frames
    source = tmp_path / preview["media"]
    source.write_bytes(video)
    with av.open(str(source)) as mp4:
        decoded = [frame.to_image() for frame in mp4.decode(video=0)]
        pixels = [
            sum((decoded[n].getpixel((18 + 20 * bit, 56))[0] > 128) << bit for bit in range(7)) for n in positions
        ]
    assert pixels == frames
    if os.getenv("STUDIO_TEST_OTIO") == "yes" or os.getenv("STUDIO_TEST_OTIOVIEW") == "yes":
        file = tmp_path / "check.otio"
        file.write_bytes(timeline.content)
        import_timeline(file, frames, [r["source_tc"] for r in rows], rate)


@pytest.mark.anyio
async def test_marker_version_scope_permission_and_formula(production):
    admin, project, other, (a, _) = production
    version = (await upload(admin, a, 3)).raise_for_status().json()["version"]
    route = f"/api/v1/versions/{version}/markers"
    post = a + f"/versions/{version}/reviews?revision=4"
    (await admin.post(post, json={"action": "意见", "message": "无打点"})).raise_for_status()
    assert (await admin.get(route)).json() == {"count": 0}
    assert (await admin.get(route + "?format=csv")).status_code == 409
    note = {"action": "意见", "message": '=1+1, "保留换行"\n下一行', "time_ms": 123}
    (await admin.post(post, json=note)).raise_for_status()
    preview = (await admin.get(route)).json()
    (await admin.post(post, json={**note, "message": "后来"})).raise_for_status()
    second = (await upload(admin, a, 4)).raise_for_status().json()["version"]
    assert (await admin.get(f"/api/v1/versions/{second}/markers")).json()["count"] == 0
    res = await admin.get(route, params={"format": "csv", "through": preview["through"]})
    rows = list(csv.DictReader(StringIO(res.content.decode("utf-8-sig"))))
    assert len(rows) == 1 and rows[0]["message"] == "'" + note["message"]
    assert (await admin.get(route)).json()["count"] == 2
    assert (await admin.get(route, params={"format": "otio", "start": "01:00:00;01"})).status_code == 422
    async with member(admin, project, "只读") as (reader, _), member(admin, other, "制作") as (outsider, _):
        for who in [reader, outsider]:
            for kind in ["preview", "csv", "otio"]:
                assert (await who.get(route, params={"format": kind})).status_code == 403


def test_minute_tenth_minute_and_day_rollover():
    rate = Fraction(30000, 1001)
    for n, tc in [
        (0, "00:00:00;00"),
        (1799, "00:00:59;29"),
        (1800, "00:01:00;02"),
        (17982, "00:10:00;00"),
        (107892, "01:00:00;00"),
        (2589407, "23:59:59;29"),
    ]:
        assert parse_tc(tc, rate) == (n, 2)
        assert timecode(n, rate, 2) == tc
    assert timecode(2589408, rate, 2) == "00:00:00;00"
    with pytest.raises(ValueError):
        parse_tc("00:01:00;01", rate)
