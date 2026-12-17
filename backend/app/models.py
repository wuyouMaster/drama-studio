from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (Index("one_demo_project", "is_demo", unique=True, postgresql_where=text("is_demo")),)
    is_demo: Mapped[bool] = mapped_column(server_default="false")
    id: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    description: Mapped[str] = mapped_column(server_default="")
    archived: Mapped[bool] = mapped_column(server_default="false")
    revision: Mapped[int] = mapped_column(server_default="1")


class Board(Base):
    """One version of a storyboard. Shot codes have meaning only inside a board."""

    __tablename__ = "boards"
    id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    subtitle: Mapped[str]
    root: Mapped[str]
    settings: Mapped[dict] = mapped_column(JSONB)


class Scene(Base):
    __tablename__ = "scenes"
    board_id: Mapped[str] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"), primary_key=True)
    code: Mapped[str] = mapped_column(primary_key=True)
    position: Mapped[int]
    info: Mapped[dict] = mapped_column(JSONB)


class Shot(Base):
    __tablename__ = "shots"
    __table_args__ = (UniqueConstraint("board_id", "code"),)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    board_id: Mapped[str] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"))
    code: Mapped[str]
    archived: Mapped[bool] = mapped_column(server_default="false")
    position: Mapped[int]
    info: Mapped[dict] = mapped_column(JSONB)


class Asset(Base):
    __tablename__ = "assets"
    id: Mapped[UUID] = mapped_column(primary_key=True)
    board_id: Mapped[str] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"), index=True)
    path: Mapped[str]
    checksum: Mapped[str | None]
    byte_size: Mapped[int | None] = mapped_column(BigInteger)
    playlist: Mapped[str | None] = mapped_column(deferred=True)
    retired: Mapped[bool] = mapped_column(server_default="false")


class Episode(Base):
    __tablename__ = "episodes"
    __table_args__ = (UniqueConstraint("project_id", "number"),)
    board_id: Mapped[str] = mapped_column(ForeignKey("boards.id"), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    number: Mapped[int]
    synopsis: Mapped[str] = mapped_column(server_default="")
    status: Mapped[str] = mapped_column(server_default="分镜中")
    archived: Mapped[bool] = mapped_column(server_default="false")
    revision: Mapped[int] = mapped_column(server_default="1")


class MediaVersion(Base):
    __tablename__ = "media_versions"
    __table_args__ = (
        UniqueConstraint("shot_id", "slot", "number"),
        Index("ix_media_queue", "slot", "processing", "created"),
        Index("one_current_version", "shot_id", "slot", unique=True, postgresql_where=text("active")),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    shot_id: Mapped[UUID] = mapped_column(ForeignKey("shots.id"), index=True)
    asset_id: Mapped[UUID] = mapped_column(ForeignKey("assets.id"))
    preview_id: Mapped[UUID | None] = mapped_column(ForeignKey("assets.id"))
    slot: Mapped[str]
    processing: Mapped[str | None]
    job: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    renditions: Mapped[list] = mapped_column(JSONB, server_default="[]")
    number: Mapped[int]
    name: Mapped[str]
    note: Mapped[str]
    review: Mapped[str | None]
    uploader_id: Mapped[UUID | None] = mapped_column(ForeignKey("accounts.id", name="fk_video_uploader"))
    replaces: Mapped[UUID | None] = mapped_column(ForeignKey("media_versions.id"), unique=True)
    active: Mapped[bool]
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Resource(Base):
    """Shared production reference, distinct from a rendered media file."""

    __tablename__ = "resources"
    __table_args__ = (UniqueConstraint("project_id", "code"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    code: Mapped[str]
    kind: Mapped[str]
    name: Mapped[str]
    description: Mapped[str]
    continuity: Mapped[str]
    archived: Mapped[bool] = mapped_column(server_default="false")
    revision: Mapped[int] = mapped_column(server_default="1")
    photos: Mapped[list] = mapped_column(JSONB, default=list)


class ShotResource(Base):
    __tablename__ = "shot_resources"
    shot_id: Mapped[UUID] = mapped_column(ForeignKey("shots.id"), primary_key=True)
    resource_id: Mapped[UUID] = mapped_column(ForeignKey("resources.id"), primary_key=True)
    basis: Mapped[str]


class ReviewEvent(Base):
    __tablename__ = "review_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("media_versions.id"), index=True)
    action: Mapped[str]
    message: Mapped[str]
    category: Mapped[str]
    reviewer: Mapped[str]
    owner: Mapped[str]
    priority: Mapped[str]
    time_ms: Mapped[int | None]
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    username: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    secret: Mapped[str]
    admin: Mapped[bool] = mapped_column(default=False)
    enabled: Mapped[bool] = mapped_column(default=True)
    temporary: Mapped[bool] = mapped_column(default=True)


class Login(Base):
    __tablename__ = "logins"
    digest: Mapped[str] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"), index=True)
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Member(Base):
    __tablename__ = "members"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    role: Mapped[str]


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    board_id: Mapped[str | None] = mapped_column(ForeignKey("episodes.board_id"))
    shot_id: Mapped[UUID | None] = mapped_column(ForeignKey("shots.id"))
    version_id: Mapped[UUID | None] = mapped_column(ForeignKey("media_versions.id"), unique=True)
    owner_id: Mapped[UUID | None] = mapped_column(ForeignKey("accounts.id"))
    title: Mapped[str]
    details: Mapped[str]
    stage: Mapped[str]
    priority: Mapped[str]
    due: Mapped[date | None]
    status: Mapped[str] = mapped_column(default="待开始")
    revision: Mapped[int] = mapped_column(server_default="1")
    history: Mapped[list] = mapped_column(JSONB, default=list)
    updated: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Notice(Base):
    __tablename__ = "notices"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    body: Mapped[str]
    url: Mapped[str]
    seen: Mapped[bool] = mapped_column(default=False)
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApiKey(Base):
    __tablename__ = "api_keys"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"), index=True)
    name: Mapped[str]
    digest: Mapped[str] = mapped_column(unique=True)
    scope: Mapped[str]
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(server_default="false")


class ApiReceipt(Base):
    __tablename__ = "api_receipts"
    key_id: Mapped[UUID] = mapped_column(ForeignKey("api_keys.id"), primary_key=True)
    request_id: Mapped[str] = mapped_column(primary_key=True)
    fingerprint: Mapped[str]
    result: Mapped[dict] = mapped_column(JSONB)
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Transfer(Base):
    __tablename__ = "transfers"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    fingerprint: Mapped[str] = mapped_column(unique=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    owner: Mapped[list] = mapped_column(JSONB)
    spec: Mapped[dict] = mapped_column(JSONB)
    digests: Mapped[list] = mapped_column(JSONB)
    received: Mapped[list] = mapped_column(JSONB, default=list)
    target: Mapped[str]
    saved_path: Mapped[str | None]
    upload_id: Mapped[str | None]
    complete: Mapped[bool] = mapped_column(default=False)
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
