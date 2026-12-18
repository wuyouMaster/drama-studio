"""D06 rehearsal. Run with backend/.venv/bin/python scripts/pilot/episode.py.

All writes use the studio's HTTP routes and a fresh local pgserver. No external model
is called. --export NEW_DIRECTORY saves a synthetic database, media, verification
report and TEST login credentials outside the checkout for a restore exercise.
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from collections import Counter
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from math import ceil
from pathlib import Path
from secrets import token_urlsafe
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4
from zipfile import ZipFile

import av
import httpx
import pgserver
from alembic import command
from alembic.config import Config
from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
CREW = {
    "admin": ("值班运维", "管理员"),
    "producer": ("制片", "制片"),
    "director": ("导演", "审核"),
    "maker": ("制作甲", "制作"),
    "artist": ("制作乙", "制作"),
    "editor": ("剪辑", "制作"),
    "viewer": ("观察员", "只读"),
}
SCENES = {
    "A": ("码头", "#203c52", "船离开泊位"),
    "B": ("船舱", "#583929", "找到旧船票"),
    "C": ("灯塔", "#315046", "灯光扫过海面"),
}
FRAMES = 72
REWORK = {"A01", "A02", "B07", "B08"}
SECOND = {"A01", "A02"}
CUT = {"C09", "C10"}


def digest(data):
    return sha256(data).hexdigest()


@dataclass
class Shot:
    code: str
    uid: str
    order: int
    reference: str
    task: str = ""
    batch: str = ""
    versions: list[dict] = field(default_factory=list)

    @property
    def owner(self):
        return "maker" if self.order % 2 else "artist"

    @property
    def latest(self):
        return self.versions[-1]["id"]


def slate(path, shot, take):
    """Burn code, take and a machine-readable counter into every frame before uploading."""
    args = [
        get_ffmpeg_exe(),
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgb24",
        "-s",
        "320x180",
        "-r",
        "24",
        "-i",
        "-",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={240 + shot.order * 10}:sample_rate=48000",
        "-t",
        str(FRAMES / 24),
        "-c:a",
        "aac",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-threads",
        "2",
        "-pix_fmt",
        "yuv420p",
        str(path),
    ]
    font = ImageFont.load_default(size=26)
    with subprocess.Popen(args, stdin=subprocess.PIPE) as ffmpeg:
        for frame in range(FRAMES):
            image = Image.new("RGB", (320, 180), SCENES[shot.code[0]][1])
            draw = ImageDraw.Draw(image)
            draw.text((24, 38), f"{shot.code}   V{take}   {frame:03d}", font=font)
            stamp = (shot.order << 10) | (take << 7) | frame
            for i in range(15):
                x = 10 + 20 * i
                draw.rectangle((x, 110, x + 16, 130), fill="white" if (stamp >> i) & 1 else "black")
            ffmpeg.stdin.write(image.tobytes())
        ffmpeg.stdin.close()
        ffmpeg.wait(timeout=20)
        assert ffmpeg.returncode == 0
    return path.read_bytes()


def verify_timeline(payload, shot, take):
    with av.open(BytesIO(payload)) as clip:
        assert clip.streams.video[0].average_rate == 24 and len(clip.streams.audio) == 1
        frames = 0
        for frame in clip.decode(video=0):
            image = frame.to_image()
            stamp = sum((image.getpixel((18 + 20 * i, 120))[0] > 128) << i for i in range(15))
            assert (stamp >> 10, (stamp >> 7) & 7, stamp & 127) == (
                shot.order,
                take,
                frames,
            ), shot.code
            frames += 1
        assert frames == FRAMES


class Pilot:
    def __init__(self, clients, folder):
        self.clients = clients
        self.folder = folder
        self.accounts = {}
        self.shots = []
        self.stats = Counter()
        self.releases = []

    def uid(self, who):
        return self.accounts[who]["id"]

    async def call(self, who, path, body=None, *, method=None, deny=None, raw=False, **kwargs):
        if path.startswith("@"):
            path = self.project + path[1:]
        method = method or ("POST" if body is not None or "files" in kwargs else "GET")
        response = await self.clients[who].request(method, "/api/v1" + path, json=body, **kwargs)
        self.stats[response.status_code] += 1
        if deny:
            assert response.status_code == deny, (path, response.status_code)
            return
        if not response.is_success:
            detail = response.json().get("detail") if response.headers.get("content-type") == "application/json" else ""
            raise RuntimeError(f"{who}: {method} {path} -> {response.status_code} {detail}")
        return response.content if raw else response.json()

    async def setup(self):
        for who, (name, role) in CREW.items():
            user = {"username": f"pilot-{who}", "password": token_urlsafe(24)}
            result = await self.call(
                "admin",
                "/setup" if who == "admin" else "/accounts",
                {**user, "name": name},
            )
            if who == "admin":
                project = await self.call(
                    "admin",
                    "/projects",
                    {"title": "内部演练 · 归航", "first_episode": "潮声"},
                )
                self.project = "/projects/" + project["id"]
                self.board = project["episode"]
            else:
                await self.call(who, "/login", user)
                old, user["password"] = user["password"], token_urlsafe(24)
                await self.call(who, "/password", {"previous": old, "password": user["password"]})
                path = "@/members/" + result["id"]
                await self.call("admin", path, {"role": role}, method="PUT")
                if who == "producer":
                    await self.call("admin", path, {"role": role, "can_sign": True}, method="PUT")
            self.accounts[who] = {**user, "id": result["id"], "role": role}
        key = await self.call("artist", "@/api-keys", {"name": "离线制作演练", "scope": "deliver"})
        self.key_id = key["id"]
        self.clients["ai"].headers["Authorization"] = "Bearer " + key["secret"]

    async def plan(self, kind, **body):
        path = "@/planning/" + kind
        peek = await self.call("producer", path, body)
        confirmed = {**body, "preview": peek["preview"], "request_id": str(uuid4())}
        return await self.call("producer", path, confirmed)

    async def storyboard(self):
        for scene, (title, color, action) in SCENES.items():
            image = Image.new("RGB", (320, 180), color)
            buf = BytesIO()
            image.save(buf, "PNG")
            photo = buf.getvalue()
            metadata = json.dumps({"name": title + "色板", "kind": "场景"})
            res = await self.call(
                "maker",
                "@/resources",
                files={"image": (scene + ".png", photo, "image/png")},
                data={"metadata": metadata},
            )
            rid = res["id"]
            inputs = await self.call("producer", "@/inputs")
            resource = next(r for r in inputs["resources"] if r["id"] == rid)
            reference = {"resource_id": rid, "photo_id": resource["photos"][0]["id"]}
            release = "@/inputs/resources/" + rid
            spec = {"revision": resource["revision"], "photo_id": reference["photo_id"]}
            preview = await self.call("producer", release + "/preview", spec)
            await self.call("producer", release + "/publish", {**spec, "token": preview["token"]})
            rows = await self.plan(
                "shots",
                board_id=self.board,
                scene=scene,
                scene_title=title,
                first=scene + "01",
                step=1,
                count=10,
                frames=FRAMES,
            )
            for i, row in enumerate(rows["rows"], 1):
                assert row["code"] == f"{scene}{i:02d}"
                shot = Shot(row["code"], row["id"], len(self.shots) + 1, digest(photo))
                self.shots.append(shot)
                script = {
                    "镜号": shot.code,
                    "场": scene,
                    "净帧": FRAMES,
                    "动作": action,
                    "景别与机位": ["全景", "中景", "近景"][i % 3],
                }
                edit = await self.call(
                    "producer",
                    f"/episodes/{self.board}/shots/{shot.uid}",
                    script,
                    params={"revision": 1, "shot_revision": 1},
                    method="PUT",
                )
                plan = {
                    "shot_revision": edit["shot_revision"],
                    "mode": "必需",
                    "items": [{**reference, "owner_id": self.uid(shot.owner)}],
                }
                await self.call("producer", "@/inputs/shots/" + shot.uid, plan, method="PUT")

    async def step(self, who, tid, rev, action, deny=None, **fields):
        return await self.call(
            who,
            f"@/tasks/{tid}/actions?revision={rev}",
            {"action": action, **fields},
            deny=deny,
        )

    async def dispatch(self):
        for who in ("maker", "artist"):
            shots = [s for s in self.shots if s.owner == who]
            jobs = await self.plan(
                "tasks",
                stage="视频",
                owner_id=self.uid(who),
                shot_ids=[s.uid for s in shots],
                start_date=date.today().isoformat(),
                due=(date.today() + timedelta(days=3)).isoformat(),
            )
            assert jobs["ready"] == jobs["created"] == 15
            by_id = {row["id"]: row["task_id"] for row in jobs["rows"]}
            for shot in shots:
                shot.task = by_id[shot.uid]
                await self.step(who, shot.task, 1, "开始制作")
            plan = {
                "label": who,
                "shots": [{"shot_id": s.uid, "task_id": s.task} for s in shots],
            }
            if who == "maker":
                batch = await self.call(who, "@/batches", {**plan, "request_id": str(uuid4())})
            else:
                batch = await self.call(
                    "ai",
                    "/ai/batches",
                    plan,
                    headers={"Idempotency-Key": "artist-inputs"},
                )
            for shot in shots:
                shot.batch = batch["id"]
        edit = await self.call(
            "producer",
            "@/tasks",
            {
                "stage": "剪辑",
                "title": "按签发清单组接",
                "board_id": self.board,
                "owner_id": self.uid("editor"),
                "prerequisites": [s.task for s in self.shots],
            },
        )
        self.edit_task = edit["id"]
        await self.step("editor", self.edit_task, 1, "开始制作", deny=409)

    async def status(self, status):
        (project,) = await self.call("producer", "/projects")
        (episode,) = project["episodes"]
        spec = {"title": episode["title"], "number": episode["number"], "status": status}
        await self.call("producer", f"/episodes/{self.board}?revision={episode['revision']}", spec, method="PUT")

    async def reviews(self):
        result = await self.call("director", "@/reviews")
        return {row["id"]: row for row in result["shots"]}

    async def tasks(self):
        return (await self.call("producer", "@/tasks"))["tasks"]

    async def upload(self, shot, mode, task_revision):
        take = len(shot.versions) + 1
        data = slate(self.folder / "slate.mp4", shot, take)
        filename = f"{shot.code}-v{take}.mp4"
        raw = (filename, data, "video/mp4")
        job = f"pilot-{shot.code}-{take}"
        note = {
            "initial": "初交",
            "repair": "按原意见逐项修正",
            "edit": "替换收尾镜头",
        }[mode]
        if shot.owner == "artist":
            path = "/ai/shots/" + shot.uid
            info = await self.call("ai", path)
            assert info["inputs"]["references"][0]["checksum"] == shot.reference
            params = {
                "revision": info["revision"],
                "shot_revision": info["shot_revision"],
                "job": job,
            }
            if mode == "initial":
                params["batch_id"] = shot.batch
            elif mode == "repair":
                assert any(e["action"] == "退回返工" and e["version_id"] == shot.latest for e in info["feedback"])
                params["replaces"] = shot.latest
            receipt = await self.call(
                "ai",
                path + "/deliveries",
                params=params,
                files={"video": raw},
                data={"note": note},
                headers={"Idempotency-Key": job},
            )
            assert await self.call("ai", "/ai/receipts/" + job) == receipt
            version = receipt["versions"][0]["id"]
        elif mode == "initial":
            receipt = await self.call(
                "maker",
                f"@/batches/{shot.batch}/{shot.uid}",
                files={"video": raw},
                data={"note": note},
            )
            version = receipt["version"]
        else:
            s = (await self.reviews())[shot.uid]
            params = {
                "revision": s["revision"],
                "shot_revision": s["shot_revision"],
                "slot": "video",
            }
            if mode == "repair":
                params["replaces"] = shot.latest
            receipt = await self.call(
                "maker",
                f"/episodes/{self.board}/shots/{shot.uid}/versions",
                params=params,
                files={"file": raw},
                data={"note": note},
            )
            version = receipt["version"]
        shot.versions.append({"id": version, "sha256": digest(data), "mode": mode})
        await self.step(shot.owner, shot.task, task_revision, "提交验收", delivery_id=version)

    async def decide(self, shot, action, *, who="director", issue=None, deny=None, **fields):
        s = (await self.reviews())[shot.uid]
        params = {"revision": s["revision"], "shot_revision": s["shot_revision"]}
        path = f"/episodes/{self.board}/shots/{shot.uid}/versions/{shot.latest}"
        if issue is not None or action == "意见":
            fields["request_id"] = str(uuid4())
        if action == "采用":
            return await self.call(who, path, method="PUT", params={**params, "active": True}, deny=deny)
        route = "/reviews" if issue is None else f"/issues/{issue}"
        return await self.call(who, path + route, {"action": action, **fields}, params=params, deny=deny)

    async def rework(self):
        # Each replacement must go back to its original maker and be explicitly
        # reattached to the original video task as well as the rework task.
        first_issue = None
        for cycle, codes in enumerate((REWORK, SECOND), 1):
            shots = [s for s in self.shots if s.code in codes]
            issues = {}
            for shot in shots:
                labels = ["核对入点", "尾帧有跳变"] if cycle == 1 else ["二次调整声音切点"]
                issues[shot.uid] = []
                for i, label in enumerate(labels):
                    event = await self.decide(
                        shot,
                        "意见",
                        message=label,
                        time_ms=250 + 2000 * i,
                        blocking=True,
                    )
                    issues[shot.uid].append(event["event_id"])
                if shot.code == "A01":
                    if cycle == 1:
                        first_issue = issues[shot.uid][0]
                    else:
                        await self.decide(shot, "重开问题", issue=first_issue, message="连看时确认入点仍不连续")
                        issues[shot.uid].append(first_issue)
                await self.decide(
                    shot,
                    "退回返工",
                    message="，".join(labels),
                    owner_id=self.uid(shot.owner),
                )
                await self.decide(shot, "开始返工", who=shot.owner)
            tasks = await self.tasks()
            by_id = {t["id"]: t for t in tasks}
            for shot in shots:
                job = by_id[shot.task]
                assert job["status"] == "进行中" and not job["delivery_id"]
                assert any(t["version_id"] == shot.latest and t["owner_id"] == self.uid(shot.owner) for t in tasks)
                await self.upload(shot, "repair", job["revision"])
                for issue in issues[shot.uid]:
                    await self.decide(
                        shot,
                        "回应问题",
                        who=shot.owner,
                        issue=issue,
                        message="修订点已逐帧复查",
                    )
                    await self.decide(shot, "通过", deny=409)
                    await self.decide(shot, "复核通过", issue=issue)

    async def approve(self, shots):
        tasks = {t["id"]: t for t in await self.tasks()}
        for shot in shots:
            await self.decide(shot, "通过")
            await self.decide(shot, "采用", who="producer")
            await self.step("producer", shot.task, tasks[shot.task]["revision"], "验收通过")

    async def render(self):
        # Start the real queue after each upload window, before taking the backup.
        from app.playback import process_one

        while process_one():
            pass
        versions = [v for s in (await self.reviews()).values() for v in s["videos"]]
        assert versions and all(v["processing"] == "已完成" and v["renditions"] for v in versions)

    async def release(self):
        second = bool(self.releases)
        scope = {"board": self.board}
        if second:
            scope["base_id"] = self.releases[0]["id"]
        preview = await self.call("producer", "@/releases/preview", scope)
        assert not preview["errors"] and not any(row["errors"] for row in preview["rows"])
        body = {**scope, "request_id": str(uuid4()), "token": preview["token"]}
        await self.call("director", "@/releases", body, deny=403)
        signed = await self.call("producer", "@/releases", body)
        assert signed["code"] == ("D002" if second else "D001") and signed["count"] == 30
        assert signed["signer"].endswith("pilot-producer")
        link = "@/releases/" + signed["id"]
        pack = await self.call("editor", link + "/package.zip", raw=True)
        record = {
            **{k: signed[k] for k in ("code", "id", "digest", "count")},
            "zip_sha256": digest(pack),
        }
        if second:
            old = await self.call("editor", "@/releases/" + scope["base_id"] + "/package.zip", raw=True)
            assert digest(old) == self.releases[0]["zip_sha256"]
            delta = await self.call("editor", link + "/package.zip?delta=true", raw=True)
            record["delta_sha256"] = digest(delta)
            with ZipFile(BytesIO(delta)) as patch:
                report = json.loads(patch.read("delta.json"))
                assert set(report["changed"]) == CUT and report["unchanged"] == 28
                assert len(report["files"]) == 2
                changed = {p: patch.read(p) for p in patch.namelist() if p.endswith(".mp4")}
                assert len(changed) == 2 and not self.timeline.keys() & changed.keys()
                self.timeline.update(changed)
                patch_manifest = patch.read("manifest.json")
        # Reassemble D002 with just D001 and the patch. The full copy is an independent cross-check.
        with ZipFile(BytesIO(pack)) as archive:
            manifest = archive.read("manifest.json")
            assert digest(manifest) == signed["digest"] == archive.read("manifest.sha256").decode().split()[0]
            data = json.loads(manifest)
            assert data["board"] == self.board and data["signer_id"] == self.uid("producer")
            if second:
                assert patch_manifest == manifest and data["base_digest"] == self.releases[0]["digest"]
                assert report == data["delta"]
            else:
                self.timeline = {p: archive.read(p) for p in archive.namelist() if p.endswith(".mp4")}
            for shot, row in zip(self.shots, data["rows"], strict=True):
                assert (row["shot_id"], row["code"], row["order"]) == (
                    shot.uid,
                    shot.code,
                    shot.order,
                )
                assert (row["timeline_in"], row["timeline_out_exclusive"]) == (
                    (shot.order - 1) * FRAMES,
                    shot.order * FRAMES,
                )
                video = row["video"]
                payload = self.timeline[video["filename"]]
                assert payload == archive.read(video["filename"])
                assert digest(payload) == video["sha256"] == shot.versions[-1]["sha256"]
                assert (video["version_id"], video["number"]) == (
                    shot.latest,
                    len(shot.versions),
                )
                assert video["audio_tracks"] == 1 and row["fps"] == 24
                verify_timeline(payload, shot, video["number"])
        for who in ("editor", "admin", "producer"):
            receipt = await self.call(who, link + "/receive", {"digest": signed["digest"]})
            assert receipt["received"]
        details = await self.call("viewer", link)
        assert details["receivers"] == 3 and not details["invalid"] and not details["voided"]
        record["receivers"] = details["receivers"]
        self.releases.append(record)
        print(
            f"{record['code']} verified: {len(self.shots)} shots, {len(self.shots) * FRAMES} frames",
            flush=True,
        )

    async def audit(self):
        rows = await self.reviews()
        tasks = await self.tasks()
        ordinary = {t["id"]: t for t in tasks}
        repairs = [t for t in tasks if t["version_id"]]
        assert len(repairs) == len(REWORK) and all(t["owner_id"] for t in repairs)
        assert all(t["status"] == "已完成" and not t["needs_assignment"] for t in tasks)
        assert len(rows) == len(self.shots) == 30
        first, again = [], []
        sources = Counter()
        issues = reopened = 0
        for shot in self.shots:
            task = ordinary[shot.task]
            assert task["delivery_id"] == shot.latest and task["owner_id"] == self.uid(shot.owner)
            submitted = {e["delivery_id"] for e in task["history"] if e["action"] == "提交验收"}
            assert submitted == {v["id"] for v in shot.versions}
            row = rows[shot.uid]
            assert [v["id"] for v in row["videos"] if v["active"]] == [shot.latest]
            for issue in row["issues"]:
                issues += 1
                assert issue["status"] == "已复核" and not issue["open"]
                response, proof = issue["history"][-2:]
                reopened += any(e["action"] == "重开问题" for e in issue["history"])
                assert response["actor_id"] == self.uid(shot.owner) and proof["actor_id"] == self.uid("director")
            for expected, actual in zip(shot.versions, reversed(row["videos"]), strict=True):
                assert expected["id"] == actual["id"] and not actual["input_check"]
                info = await self.call("producer", f"@/shots/{shot.uid}/brief?version={actual['id']}")
                origin = info["origin"]
                assert origin["references"][0]["checksum"] == shot.reference and origin["script"]["镜号"] == shot.code
                assert origin["actor_id"] == self.uid(shot.owner)
                assert origin["key_id"] == (self.key_id if shot.owner == "artist" else None)
                sources[origin["source"]] += 1
                if expected["mode"] == "initial":
                    assert origin["batch_id"] == shot.batch and origin["task_id"] == shot.task
                if expected["mode"] == "repair":
                    assert actual["replaces"] == shot.versions[actual["number"] - 2]["id"]
                director_events = [e for e in actual["events"] if e["actor_id"] == self.uid("director")]
                assert director_events and any(e["action"] in {"通过", "退回返工"} for e in director_events)
                submitted_at = datetime.fromisoformat(actual["created"])
                wait = min(
                    (datetime.fromisoformat(e["created"]) - submitted_at).total_seconds() for e in director_events
                )
                if expected["mode"] == "initial":
                    first.append(wait)
                elif expected["mode"] == "repair":
                    verified = [
                        datetime.fromisoformat(e["created"])
                        for i in row["issues"]
                        for e in i["history"]
                        if e["version"] == actual["id"] and e["action"] == "复核通过"
                    ]
                    again.append((max(verified) - submitted_at).total_seconds())
        assert reopened == 1 and issues == 10 and sources == {"网页": 19, "AI": 19}
        desk = await self.call("producer", "/desk")
        for metric, total in {"work": 36, "picture": 30, "delivery": 30}.items():
            assert desk["progress"][metric] == {"done": total, "total": total}
        return {
            "sources": dict(sources),
            "issues": issues,
            "reopened": reopened,
            "traceable": sum(sources.values()),
            "rework_tasks": len(repairs),
            "shots": len(rows),
            "frames_per_release": len(rows) * FRAMES,
            "delta": sorted(CUT),
            "progress": desk["progress"],
            "initial_review_s": distribution(first),
            "rework_review_s": distribution(again),
        }

    async def run(self):
        await self.setup()
        await self.call("admin", "/storage", {"mode": "local", "prefix": "pilot-archive"}, method="PUT")
        await self.storyboard()
        await self.status("制作中")
        await self.dispatch()
        for shot in self.shots:
            await self.upload(shot, "initial", 2)
        print("30 initial takes submitted", flush=True)
        await self.status("待审核")
        await self.rework()
        await self.approve(self.shots)
        await self.render()
        await self.step("editor", self.edit_task, 1, "开始制作")
        await self.release()
        replacements = [s for s in self.shots if s.code in CUT]
        ordinary = {t["id"]: t for t in await self.tasks()}
        for shot in replacements:
            rev = ordinary[shot.task]["revision"]
            await self.step("producer", shot.task, rev, "重新打开")
            await self.step(shot.owner, shot.task, rev + 1, "开始制作")
            await self.upload(shot, "edit", rev + 2)
        await self.step("editor", self.edit_task, 2, "提交验收", deny=409)
        await self.approve(replacements)
        await self.render()
        await self.release()
        await self.step(
            "editor",
            self.edit_task,
            2,
            "提交验收",
            message="差量重建成功，逐帧核对无误",
        )
        await self.step("producer", self.edit_task, 3, "验收通过")
        # Reviewers have no release-receipt authority. Verify their approval as
        # a separate QA task and keep it distinct from the three actual receipts.
        qa = await self.call(
            "producer",
            "@/tasks",
            {
                "title": "核对终版镜序、采用版与返工意见",
                "stage": "审核",
                "owner_id": self.uid("director"),
                "board_id": self.board,
                "prerequisites": [self.edit_task],
            },
        )
        await self.step("director", qa["id"], 1, "开始制作")
        release = await self.call("director", "@/releases/" + self.releases[-1]["id"])
        checked = await self.reviews()
        for row in release["rows"]:
            s = checked[row["shot_id"]]
            assert not any(i["open"] for i in s["issues"])
            assert [v["id"] for v in s["videos"] if v["active"] and v["review"] == "已通过"] == [
                row["video"]["version_id"]
            ]
        await self.step("director", qa["id"], 2, "提交验收", message="演练 D002 原片与采用版一致，阻塞意见已复核")
        await self.step("producer", qa["id"], 3, "验收通过")
        await self.status("已完成")
        metrics = await self.audit()
        await self.call("artist", "@/api-keys/" + self.key_id, method="DELETE")
        await self.call("ai", "/ai/project", deny=401)
        for who in CREW:
            await self.call(who, "/logout", {})
        return {
            "project": self.project.split("/")[-1],
            "board": self.board,
            "media_root": os.environ["MEDIA_DIR"],
            "accounts": {
                who: {k: v for k, v in user.items() if k != "password"} for who, user in self.accounts.items()
            },
            "releases": self.releases,
            "http": dict(self.stats),
            "metrics": metrics,
            "ledger": [vars(s) for s in self.shots],
        }


def distribution(values):
    return {
        "n": len(values),
        "median": round(median(values), 3),
        "p90": round(sorted(values)[ceil(0.9 * len(values)) - 1], 3),
    }


async def simulate(folder):
    from app.main import app

    async with AsyncExitStack() as stack:
        clients = {}
        for who in (*CREW, "ai"):
            transport = httpx.ASGITransport(app=app)
            clients[who] = await stack.enter_async_context(
                httpx.AsyncClient(transport=transport, base_url="http://test", trust_env=False)
            )
        pilot = Pilot(clients, folder)
        report = await pilot.run()
        return report, pilot.accounts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export",
        type=Path,
        help="Create a private directory outside the repository for restore testing",
    )
    export = parser.parse_args().export
    if not __debug__:
        parser.error("Run without -O to enable verification.")
    if export:
        export = export.resolve()
        if export.is_relative_to(ROOT):
            parser.error("Test credentials and media must stay outside the repository.")
        export.mkdir(mode=0o700, exist_ok=False)
    started = monotonic()
    sys.path.insert(0, str(ROOT / "backend"))
    for key in list(os.environ):
        if key.startswith(("STUDIO_", "OSS_", "DATABASE_", "MEDIA_", "V10_", "PG", "POSTGRES_")):
            del os.environ[key]
    with TemporaryDirectory(prefix="pilot-") as folder:
        tmp = Path(folder).resolve()
        (tmp / "pg").mkdir()
        with pgserver.get_server(tmp / "pg") as pg:
            os.environ.update(
                DATABASE_URL=pg.get_uri(),
                MEDIA_DIR=str((export or tmp) / "media"),
                STUDIO_STORAGE_CONFIG=str((export or tmp) / "config" / "storage.json"),
                STUDIO_MCP_ROOT=str(tmp / "exchange"),
                STUDIO_V10_CONFIG=str(tmp / "v10.json"),
            )
            command.upgrade(Config(str(ROOT / "backend/alembic.ini")), "head")
            report, accounts = asyncio.run(simulate(tmp))
            from app.db import engine

            if export:
                from restore_probe import table_versions

                with engine().connect() as conn:
                    report["tables"] = table_versions(conn)
                report["files"] = {
                    str(path.relative_to(export)): digest(path.read_bytes())
                    for folder in ("media", "config")
                    for path in (export / folder).rglob("*")
                    if path.is_file()
                }
            engine().dispose()
            report["elapsed_s"] = round(monotonic() - started, 3)
            if export:
                dump = Path(pgserver.__file__).parent / "pginstall" / "bin" / "pg_dump"
                subprocess.run(
                    [
                        dump,
                        "-Fc",
                        "--no-owner",
                        "--no-acl",
                        "-f",
                        export / "studio.dump",
                        pg.get_uri(),
                    ],
                    check=True,
                )
                report["dump_sha256"] = digest((export / "studio.dump").read_bytes())
                for name, data in (("report", report), ("accounts", accounts)):
                    path = export / f"{name}.json"
                    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
                    path.chmod(0o600)
            print(
                json.dumps(
                    {k: report[k] for k in ("releases", "metrics", "http", "elapsed_s")},
                    ensure_ascii=False,
                )
            )


if __name__ == "__main__":
    main()
