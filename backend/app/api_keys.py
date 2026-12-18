"""Browser-only key management. AI operations never accept a browser session."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .access import ADMIN, MAKE, Database, Raw, activity, actor, digest, require
from .mcp_files import location
from .models import Account, ApiKey, ApiReceipt, Project
from .studio import FormData

router = APIRouter(prefix="/api/v1/projects/{key}/api-keys", tags=["项目密钥"])
Scope = Literal["read", "deliver"]


class KeyData(FormData):
    name: str = Field(min_length=1, max_length=60)
    scope: Scope = "read"
    days: int = Field(default=30, ge=1, le=90)


def visible(db, key):
    role = require(db, key, MAKE)
    query = select(ApiKey).where(ApiKey.project_id == key)
    if role not in {ADMIN, "制片"}:
        query = query.where(ApiKey.account_id == actor(db).id)
    return query


@router.get("")
def list_keys(key: str, db: Database):
    keys = visible(db, key)
    now = datetime.now(UTC)
    items = [
        {
            "id": k.id,
            "exchange_dir": str(location(k.id)),
            "name": k.name,
            "owner": owner,
            "scope": k.scope,
            "expires": k.expires,
            "last_mcp_at": k.last_mcp_at,
            "last_mcp_transport": k.last_mcp_transport,
            "status": "已撤销" if k.revoked else "已过期" if k.expires <= now else "有效",
        }
        for k, owner in db.execute(keys.add_columns(Account.name).join(Account).order_by(ApiKey.expires.desc()))
    ]
    recent = db.scalars(
        select(ApiReceipt)
        .where(ApiReceipt.key_id.in_(keys.with_only_columns(ApiKey.id)))
        .order_by(ApiReceipt.created.desc())
        .limit(10)
    )
    return {
        "launcher": os.getenv(
            "STUDIO_STDIO_LAUNCHER", str(Path(__file__).resolve().parents[2] / "scripts" / "studio-mcp")
        ),
        "items": items,
        "recent": [
            {
                "key": r.key_id,
                "created": r.created,
                "request": r.request_id,
                "action": r.result["action"],
                "code": r.result["code"],
            }
            for r in recent
        ],
    }


@router.post("", status_code=201)
def issue_key(key: str, data: KeyData, db: Database):
    user = actor(db)
    require(db, key, MAKE)
    project = db.get(Project, key)
    if not project or project.archived or user.temporary or not user.enabled:
        raise HTTPException(403, "项目或账号不可用")
    secret = "ds_" + token_urlsafe(32)
    item = ApiKey(
        account_id=user.id,
        project_id=key,
        name=data.name,
        scope=data.scope,
        expires=datetime.now(UTC) + timedelta(days=data.days),
        digest=digest(secret),
    )
    db.add(item)
    db.flush()
    activity(db, key, "创建项目密钥", item.id, scope=item.scope)
    result = {"id": item.id, "secret": secret}
    db.commit()
    return result


@router.delete("/{uid}")
def revoke_key(key: str, uid: UUID, db: Database):
    item = db.scalar(visible(db, key).where(ApiKey.id == uid).with_for_update())
    if not item:
        raise HTTPException(404, "未找到密钥")
    if not item.revoked:
        activity(db, key, "撤销项目密钥", item.id, scope=item.scope)
    item.revoked = True
    db.commit()
    return {"id": uid}


def authenticate(
    request: Request,
    db: Raw,
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
):
    writing = request.method == "POST"
    query = select(ApiKey).where(ApiKey.digest == digest(auth.credentials)) if auth else None
    # Serialize writes per key so retries cannot race the receipt commit.
    key = db.scalar(query.with_for_update() if writing else query) if auth else None
    user = db.get(Account, key.account_id) if key else None
    if not user or key.revoked or key.expires <= datetime.now(UTC) or not user.enabled or user.temporary:
        raise HTTPException(401, "请提供有效的项目密钥", headers={"WWW-Authenticate": "Bearer"})
    db.info.update(actor=user, api_key=key)
    require(db, key.project_id, MAKE)
    if db.get(Project, key.project_id).archived:
        raise HTTPException(403, "项目已归档")
    if writing and key.scope != "deliver":
        raise HTTPException(403, "请使用制作交付密钥")
    return db


ApiDB = Annotated[Session, Depends(authenticate)]
