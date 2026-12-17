"""Session authentication and project-scoped authorization."""

import os
from collections import deque
from datetime import UTC, datetime, timedelta
from hashlib import scrypt, sha256
from secrets import compare_digest, token_bytes, token_urlsafe
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from .db import session
from .models import Account, ApiKey, Login, Member, Notice, Project

router = APIRouter(prefix="/api/v1")
Raw = Annotated[Session, Depends(session)]
Password = Annotated[str, Field(min_length=10, max_length=128)]
Role = Literal["制片", "制作", "审核", "只读"]
MANAGE = {"制片"}
MAKE = MANAGE | {"制作"}
CHECK = MANAGE | {"审核"}
WORK = MAKE | CHECK
ADMIN = "管理员"
COOKIE = "studio_session"
TTL = 12 * 3600


def encode(value, salt=None):
    salt = salt or token_bytes(16)
    key = scrypt(value.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)
    return salt.hex() + ":" + key.hex()


def matches(secret, value):
    return compare_digest(secret, encode(value, bytes.fromhex(secret.split(":")[0])))


def digest(token):
    return sha256(token.encode()).hexdigest()


def current(request, db):
    cookie = request.cookies.get(COOKIE)
    if cookie:
        return db.scalar(
            select(Account)
            .join(Login)
            .where(Login.digest == digest(cookie), Login.expires > datetime.now(UTC), Account.enabled)
        )


def authenticated(request: Request, db: Raw):
    user = current(request, db)
    if not user or user.temporary:
        raise HTTPException(401, "请登录或先修改临时密码")
    db.info["actor"] = user
    return db


Database = Annotated[Session, Depends(authenticated)]


def actor(db):
    return db.info["actor"]


def admin(db):
    if not actor(db).admin:
        raise HTTPException(403, "需要管理员权限")


def permissions(db, user):
    return dict(db.execute(select(Member.project_id, Member.role).where(Member.account_id == user.id)).all())


def require(db, project, allowed=None):
    if actor(db).admin:
        return ADMIN
    entry = db.get(Member, (project, actor(db).id))
    if not entry or allowed is not None and entry.role not in allowed:
        raise HTTPException(403, "没有该项目的操作权限")
    return entry.role


def people(db, project):
    return db.execute(
        select(Account, Member.role)
        .outerjoin(Member, (Member.account_id == Account.id) & (Member.project_id == project))
        .where(Account.enabled, Account.admin | Member.role.is_not(None))
        .order_by(Account.username)
    ).all()


def profile(user, role=None):
    return {
        "id": user.id,
        "name": user.name,
        "username": user.username,
        "role": ADMIN if user.admin else role,
        "enabled": user.enabled,
        "temporary": user.temporary,
    }


def roster(db, project):
    return [profile(u, r) for u, r in people(db, project)]


def tell(db, project, recipients, body, url):
    for uid in set(recipients) - {None, actor(db).id}:
        db.add(Notice(account_id=uid, project_id=project, body=body, url=url))


def issue(request, response, db, user):
    token = token_urlsafe(32)
    now = datetime.now(UTC)
    old = digest(request.cookies.get(COOKIE, ""))
    db.execute(delete(Login).where((Login.expires <= now) | (Login.digest == old)))
    db.add(Login(account_id=user.id, digest=digest(token), expires=now + timedelta(seconds=TTL)))
    db.commit()
    response.set_cookie(COOKIE, token, max_age=TTL, httponly=True, secure=request.url.scheme == "https", samesite="lax")
    return {"id": user.id}


class Credentials(BaseModel):
    username: str = Field(pattern="^[a-zA-Z0-9_-]{2,40}$")
    password: str = Field(min_length=1, max_length=128)


class Signup(Credentials):
    name: str = Field(min_length=1, max_length=40)
    password: Password


class Setup(Signup):
    setup_token: str = Field(default="", repr=False)


class PasswordChange(BaseModel):
    previous: str = Field(max_length=128)
    password: Password


def create(db, data, initial):
    name = data.name.strip()
    if not name or not data.password.strip():
        raise HTTPException(422, "请填写姓名和密码")
    username = data.username.lower()
    if db.scalar(select(Account).where(Account.username == username)):
        raise HTTPException(409, "登录名已使用")
    user = Account(name=name, username=username, admin=initial, temporary=not initial, secret=encode(data.password))
    db.add(user)
    db.flush()
    return user


@router.get("/session")
def status(request: Request, db: Raw):
    user = current(request, db)
    if not user:
        initial = db.scalar(select(Account.id).limit(1)) is None
        if initial and os.getenv("STUDIO_SETUP_TOKEN"):
            return {"setup": True, "requires_setup_token": True}
        return {"setup": initial}
    return {"user": profile(user), "roles": permissions(db, user) if not user.temporary else {}}


@router.post("/setup", status_code=201)
def setup(data: Setup, request: Request, response: Response, db: Raw):
    token = os.getenv("STUDIO_SETUP_TOKEN")
    if token:
        if len(token) < 32 or not compare_digest(token.encode(), data.setup_token.encode()):
            raise HTTPException(403, "初始化码无效，请核对部署配置中的 STUDIO_SETUP_TOKEN")
    elif not request.client or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "请在服务所在电脑初始化")
    db.execute(text("LOCK TABLE accounts IN SHARE ROW EXCLUSIVE MODE"))
    if db.scalar(select(Account.id).limit(1)):
        raise HTTPException(409, "管理员已初始化")
    return issue(request, response, db, create(db, data, True))


_attempts = deque()
_lock = Lock()


def throttle():
    now = monotonic()
    with _lock:
        while _attempts and now - _attempts[0] > 60:
            _attempts.popleft()
        if len(_attempts) >= 30:
            raise HTTPException(429, "登录请求过多，请稍后再试")
        _attempts.append(now)


@router.post("/login")
def login(data: Credentials, request: Request, response: Response, db: Raw):
    throttle()
    user = db.scalar(select(Account).where(Account.username == data.username.lower()).with_for_update())
    if not user or not user.enabled or not matches(user.secret, data.password):
        raise HTTPException(401, "账号或密码错误，或账号已停用")
    return issue(request, response, db, user)


@router.post("/password")
def password(data: PasswordChange, request: Request, response: Response, db: Raw):
    throttle()
    user = current(request, db)
    if not user:
        raise HTTPException(401, "请重新登录")
    db.refresh(user, with_for_update=True)
    if not matches(user.secret, data.previous):
        raise HTTPException(403, "原密码错误")
    if data.password == data.previous or not data.password.strip():
        raise HTTPException(422, "请设置不同的新密码")
    db.execute(delete(Login).where(Login.account_id == user.id))
    revoke_keys(db, user.id)
    user.secret = encode(data.password)
    user.temporary = False
    return issue(request, response, db, user)


@router.post("/logout")
def logout(request: Request, response: Response, db: Raw):
    db.execute(delete(Login).where(Login.digest == digest(request.cookies.get(COOKIE, ""))))
    db.commit()
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/accounts")
def accounts(db: Database):
    admin(db)
    return [{**profile(u), "roles": permissions(db, u)} for u in db.scalars(select(Account).order_by(Account.username))]


@router.post("/accounts", status_code=201)
def add_account(data: Signup, db: Database):
    admin(db)
    db.execute(text("LOCK TABLE accounts IN SHARE ROW EXCLUSIVE MODE"))
    user = create(db, data, False)
    db.commit()
    return {"id": user.id}


def revoke_keys(db, uid, project=None):
    query = update(ApiKey).where(ApiKey.account_id == uid)
    if project:
        query = query.where(ApiKey.project_id == project)
    db.execute(query.values(revoked=True))


class Update(BaseModel):
    enabled: bool | None = None
    password: Password | None = None


@router.put("/accounts/{uid}")
def update_account(uid: UUID, data: Update, db: Database):
    admin(db)
    user = db.get(Account, uid, with_for_update=True)
    if not user or user.admin:
        raise HTTPException(409, "只能管理普通成员账号")
    if data.enabled is not None:
        user.enabled = data.enabled
    if data.password:
        if not data.password.strip():
            raise HTTPException(422, "请填写有效密码")
        user.secret = encode(data.password)
        user.temporary = True
    if data.enabled is False or data.password:
        revoke_keys(db, uid)
    db.execute(delete(Login).where(Login.account_id == uid))
    db.commit()
    return {"id": uid}


class Grant(BaseModel):
    role: Role | None


@router.put("/projects/{key}/members/{uid}")
def grant(key: str, uid: UUID, data: Grant, db: Database):
    admin(db)
    user = db.get(Account, uid, with_for_update=True)
    if not user or user.admin or not db.get(Project, key):
        raise HTTPException(404, "项目或成员不可用")
    entry = db.get(Member, (key, uid))
    if entry and entry.role != data.role:
        revoke_keys(db, uid, key)
    if data.role:
        if not entry:
            entry = Member(project_id=key, account_id=uid)
            db.add(entry)
        entry.role = data.role
        tell(db, key, [uid], f"你的项目角色已设为「{data.role}」", f"/?project={key}")
    elif entry:
        db.delete(entry)
        db.execute(delete(Notice).where(Notice.project_id == key, Notice.account_id == uid))
    db.commit()
    return {"id": uid}


@router.get("/notices")
def notices(db: Database):
    user = actor(db)
    query = select(Notice, Project.title).join(Project).where(Notice.account_id == user.id)
    if not user.admin:
        query = query.where(Notice.project_id.in_(permissions(db, user).keys()))
    return [
        {"id": n.id, "project": title, "body": n.body, "url": n.url, "seen": n.seen, "created": n.created}
        for n, title in db.execute(query.order_by(Notice.seen, Notice.id.desc()).limit(100))
    ]


@router.put("/notices")
def mark(db: Database, notice: int | None = None):
    query = update(Notice).where(Notice.account_id == actor(db).id)
    if notice is not None:
        query = query.where(Notice.id == notice)
    db.execute(query.values(seen=True))
    db.commit()
    return {"ok": True}
