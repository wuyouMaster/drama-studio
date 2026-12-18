"""Build an ordinary editable project in the caller's transaction, without sending notifications."""

from datetime import UTC, datetime, timedelta
from functools import cache
from uuid import uuid4

from .demo_content import assignments, resources, scenes
from .demo_files import asset, board_root, photo
from .episodes import stamp
from .models import (
    Board,
    Episode,
    MediaVersion,
    Resource,
    ReviewEvent,
    Scene,
    Shot,
    ShotResource,
    Task,
)
from .studio import ShotData

QUEUE = {
    (1, "A02"): "待审核",
    (1, "B03"): "待复审",
    (1, "B05"): "返工中",
    (1, "D03"): "待审核",
    (1, "E01"): "待审核",
    (2, "A02"): "返工中",
    (2, "B03"): "待审核",
}


def seed(db, project, user, locale, board_ids):
    def t(zh, en):
        return en if locale == "en" else zh

    @cache
    def file(board, filename):
        return asset(db, board, filename).id

    # The same still or clip can be referenced by many versions, but never across boards.
    refs = {}
    still = {}
    for code, pictures, name, description, continuity in resources(t):
        filenames = [f"{p}.webp" for p in pictures.split()]
        if filenames:
            still[code] = filenames[0]
        refs[code] = Resource(
            project_id=project.id,
            code=code,
            name=name,
            kind={"C": "人物", "S": "场景", "D": "道具"}[code[0]],
            description=description,
            continuity=continuity,
            photos=[photo(board_ids[0], filename) for filename in filenames],
        )
    db.add_all(refs.values())
    db.flush()

    specs = [
        (
            t("末班列车", "The Last Train"),
            t("海岸线停运前的最后一个黄昏。", "One last ride along the coast."),
            "待审核",
            "B01",
            "B06",
            32,
            24,
        ),
        (
            t("灯塔来信", "Lighthouse Mail"),
            t("一封信，迟了整整十年。", "A letter arrives ten years late."),
            "制作中",
            "B03",
            "B03",
            19,
            8,
        ),
    ]
    shots = {}
    for n, (board, spec) in enumerate(zip(board_ids, specs, strict=True), 1):
        title, synopsis, status, cover, banner, pairs, accepted = spec
        db.add(
            Board(
                id=board,
                project_id=project.id,
                subtitle=title,
                root=str(board_root(board)),
                settings={"fps": 24, "documents": [], "cover": cover, "banner": banner},
            )
        )
        db.flush()
        db.add(
            Episode(
                board_id=board,
                project_id=project.id,
                number=n,
                synopsis=synopsis,
                status=status,
            )
        )
        pending = []
        position = 0
        for index, (name, aim, takes) in enumerate(scenes(t, n), 1):
            key = chr(64 + index)
            axis = refs[takes[0][0][0]].continuity
            db.add(
                Scene(
                    board_id=board,
                    code=key,
                    position=index,
                    info={"k": key, "title": name, "aim": aim, "axis": axis, "state": ""},
                )
            )
            for i, (links, action, line) in enumerate(takes, 1):
                code = f"{key}{i:02d}"
                start, end = links[:2]
                cast = [refs[k].name for k in links if k.startswith("C")]
                first, last = refs[start].description, refs[end].description
                check = " ".join(refs[k].continuity for k in links if k.startswith("D")) or refs[start].continuity
                data = ShotData(
                    镜号=code,
                    场=key,
                    净帧=120,
                    动作=action,
                    首帧=first,
                    尾帧=last,
                    景别与机位=t("中近景", "Medium close-up") if cast else t("远景", "Wide shot"),
                    运镜=t("缓推", "Slow push in") if cast else t("横移", "Track sideways"),
                    角色=cast[0] if cast else "",
                    台词=line,
                    录音方式=t("同期声", "Location sound") if line else t("环境声", "Ambience"),
                    核对=check,
                    参考编号=" ".join(links),
                    首图提示=first,
                    尾图提示=last,
                    H3提示=action,
                )
                cursor = position * 120
                info = dict(
                    data.model_dump(exclude={"场次"}),
                    frames=None,
                    首尾图="待出图",
                    source=code,
                    工作流=None,
                    全片入=stamp(cursor),
                    对白区间=f"{stamp(cursor + 24)} — {stamp(cursor + 96)}" if line else "",
                )
                position += 1
                shot = Shot(id=uuid4(), board_id=board, code=code, position=position, info=info)
                db.add(shot)
                shots[n, code] = shot
                pending.append((shot, links))
        if n == 1:
            target = db.get(Board, board)
            target.settings = {**target.settings, "demo_guide": str(shots[1, "B03"].id)}
        db.flush()

        for shot, links in pending:
            for k in links:
                db.add(ShotResource(shot_id=shot.id, resource_id=refs[k].id, basis="手动关联"))
            if shot.position > pairs:
                continue
            for slot, k in zip(("S", "E"), links):
                picture = file(board, still[k])
                db.add(
                    MediaVersion(
                        shot_id=shot.id,
                        slot=slot,
                        number=1,
                        name=f"{shot.code}_{slot}.webp",
                        asset_id=picture,
                        preview_id=picture,
                        active=True,
                        note="",
                        uploader_id=user.id,
                    )
                )
            review = QUEUE.get((n, shot.code))
            if not review and accepted:
                review = "已通过"
                accepted -= 1
            if review:
                _video(
                    db,
                    project,
                    user,
                    t,
                    file,
                    shot,
                    review,
                    still[links[0]],
                    still[links[1]],
                    n == 1,
                )
    db.flush()

    for n, code, stage, title, status, days in assignments(t):
        due = datetime.now(UTC).date() + timedelta(days=days)
        db.add(
            Task(
                project_id=project.id,
                board_id=board_ids[n - 1] if n else None,
                shot_id=shots[n, code].id if code else None,
                title=title,
                stage=stage,
                requirement="视频" if stage == "视频" else "说明",
                priority="普通",
                status=status,
                details="",
                owner_id=user.id,
                due=due,
            )
        )
    db.flush()


def _video(db, project, user, t, file, shot, review, first, last, urgent):
    def take(picture, state, replaces=None, note=""):
        number = 2 if replaces else 1
        video = MediaVersion(
            shot_id=shot.id,
            slot="video",
            duration_ms=5000,
            number=number,
            name=f"{shot.code}_v{number}.mp4",
            asset_id=file(shot.board_id, picture.replace(".webp", ".mp4")),
            preview_id=file(shot.board_id, picture),
            processing="已完成",
            job={"stage": "已完成", "progress": 100},
            uploader_id=user.id,
            active=state == "已通过",
            review=state,
            note=note,
            replaces=replaces,
        )
        db.add(video)
        db.flush()
        return video

    priority = "紧急" if urgent else "普通"
    reviewer = t("演示制片", "Demo Studio")

    def event(video, action, message="", owner=""):
        db.add(
            ReviewEvent(
                version_id=video.id,
                action=action,
                message=message,
                category="画面",
                reviewer=reviewer,
                owner=owner,
                priority=priority if owner else "普通",
                time_ms=1250 if action == "退回返工" else None,
            )
        )

    resubmitted = review == "待复审"
    video = take(first, "已重交" if resubmitted else review)
    if review == "已通过":
        event(video, "通过并采用")
    if review not in ("返工中", "待复审"):
        return
    message = (
        t(
            "开场从车窗内拍，让观众先看到许岚的反应，再看清远处的灯塔。",
            "Open inside the carriage so we see Lan’s reaction before the lighthouse comes into focus.",
        )
        if resubmitted
        else t("统一前后镜头的色温。", "Match the color temperature across the cut.")
    )
    event(video, "退回返工", message, reviewer)
    event(video, "开始返工", owner=reviewer)
    if resubmitted:
        note = t(
            "改用车内视角，灯塔提前两秒入画。",
            "Switch to the interior view and bring in the beacon two seconds earlier.",
        )
        event(video, "重交新版", f"V2 · {note}")
        video = take(last, review, video.id, note)
    db.add(
        Task(
            project_id=project.id,
            board_id=shot.board_id,
            shot_id=shot.id,
            version_id=video.id,
            owner_id=user.id,
            title=f"{shot.code} · " + t("视频返工", "Video rework"),
            stage="返工",
            details=message,
            priority=priority,
            status="待验收" if resubmitted else "进行中",
        )
    )
