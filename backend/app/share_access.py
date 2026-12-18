"""Guest credentials live outside database and media backups. No studio login is granted."""

import os
from datetime import UTC, datetime
from pathlib import Path
from secrets import compare_digest, token_urlsafe
from uuid import UUID

from fastapi import HTTPException, Request
from sqlalchemy import select, text

from .access import digest
from .episodes import media_dir
from .models import Account, Episode, ExternalShare, Member, Project, Shot, Task

COOKIE = "weave_guest"


def enabled():
    return os.getenv("STUDIO_EXTERNAL_SHARING", "1").lower() in {"1", "true", "yes"}


def missing():
    return HTTPException(404, "链接已失效或无访问权限")


def seal(uid):
    return Path(os.getenv("STUDIO_SHARE_DIR") or media_dir().parent / ".guest-access") / str(UUID(str(uid)))


def instance(db):
    # pg_dump records a refresh, not the contents of the materialized view.
    # A normal database restart preserves the ID. A logical restore regenerates it.
    if "share_instance" not in db.info:
        db.info["share_instance"] = str(db.scalar(text("SELECT id FROM share_instance")))
    return db.info["share_instance"]


def session_code(token):
    return digest("guest-session/" + token)


def issue_token(db, share):
    token = token_urlsafe(32)
    path = seal(share.id)
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("x", encoding="ascii") as f:
            path.chmod(0o600)
            f.write("\n".join([instance(db), digest(token), digest(session_code(token))]))
            f.flush()
            os.fsync(f.fileno())
    except OSError as exc:
        raise HTTPException(503, "无法写入外部访问凭证，请检查权限目录") from exc
    return token


def credential(db, share, value=None, opening=False):
    try:
        signature, invite, session = seal(share.id).read_text("ascii").splitlines()
    except (OSError, ValueError):
        return False
    return signature == instance(db) and (
        value is None or compare_digest(digest(value), invite if opening else session)
    )


def invalidate(db, key=None, issuer=None, clients_only=False, shots=None):
    """Caller holds the project or issuer lock. Re-granting a role never revives an old URL."""
    q = select(ExternalShare).where(ExternalShare.revoked.is_(None))
    if key is not None:
        q = q.where(ExternalShare.project_id == key)
    if issuer is not None:
        q = q.where(ExternalShare.actor_id == issuer)
    if clients_only:
        q = q.where(ExternalShare.kind == "client")
    for share in db.scalars(q.order_by(ExternalShare.id).with_for_update()):
        if shots is None or any(row["shot_id"] in shots for row in share.items):
            retire(share, "授权范围已变化")


def retire(share, reason):
    share.revoked = datetime.now(UTC)
    share.reason = reason
    try:
        seal(share.id).unlink(missing_ok=True)
    except OSError as exc:
        raise HTTPException(503, "无法撤销外部访问凭证，请检查权限目录") from exc


def status(db, share, *, verified=False):
    if share.revoked:
        return "revoked"
    if share.expires <= datetime.now(UTC):
        return "expired"
    if not verified and not credential(db, share):
        return "invalid"
    issuer = db.get(Account, share.actor_id)
    if not issuer or not issuer.enabled or issuer.temporary or db.get(Project, share.project_id).archived:
        return "invalid"
    if not issuer.admin:
        member = db.get(Member, (share.project_id, issuer.id))
        if not member or member.role != "制片" or (share.kind == "client" and not member.can_sign):
            return "invalid"
    ids = [UUID(row["shot_id"]) for row in share.items]
    scope = set(
        db.scalars(
            select(Shot.id)
            .join(Episode, Episode.board_id == Shot.board_id)
            .where(Shot.id.in_(ids), Episode.project_id == share.project_id, ~Episode.archived, ~Shot.archived)
        )
    )
    if not set(ids).issubset(scope):
        return "invalid"
    if share.kind == "vendor":
        tasks = {
            str(t.id): t
            for t in db.scalars(
                select(Task).where(
                    Task.project_id == share.project_id, Task.id.in_([UUID(row["task"]) for row in share.items])
                )
            )
        }
        for row in share.items:
            task = tasks.get(row["task"])
            if (
                not task
                or str(task.owner_id) != row["owner"]
                or str(task.shot_id) != row["shot_id"]
                or (task.revision != row["revision"] and not (row["delivered"] and task.status == "已完成"))
            ):
                return "invalid"
    return "active"


def guest(db, uid, request: Request, *, token=None, write=False):
    if not enabled():
        raise missing()
    share = db.get(ExternalShare, uid, with_for_update=write, populate_existing=True)
    value = token if token is not None else request.cookies.get(COOKIE)
    if (
        not share
        or not value
        or not credential(db, share, value, token is not None)
        or status(db, share, verified=True) != "active"
    ):
        raise missing()
    return share


def selected(share, item, kind):
    if share.kind == kind:
        for row in share.items:
            if row["id"] == str(item):
                return row
    raise missing()
