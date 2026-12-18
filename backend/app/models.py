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
    input_plan: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    required: Mapped[bool] = mapped_column(server_default="true")
    revision: Mapped[int] = mapped_column(server_default="1")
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
    origin: Mapped[dict | None] = mapped_column(JSONB)
    input_check: Mapped[bool] = mapped_column(server_default="false")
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
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)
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
    published_photo: Mapped[str | None]
    publish_number: Mapped[int] = mapped_column(server_default="0")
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
    __table_args__ = (UniqueConstraint("actor_id", "request_id", name="review_request_once"),)
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("accounts.id"))
    request_id: Mapped[UUID | None]
    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("media_versions.id"), index=True)
    action: Mapped[str]
    message: Mapped[str]
    category: Mapped[str]
    reviewer: Mapped[str]
    owner: Mapped[str]
    priority: Mapped[str]
    drawing: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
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
    can_sign: Mapped[bool] = mapped_column(server_default="false")
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    role: Mapped[str]


class Task(Base):
    start_date: Mapped[date | None]
    prerequisites: Mapped[list[str]] = mapped_column(JSONB, server_default="[]")
    prerequisite_stage: Mapped[str | None]
    check_inputs: Mapped[bool] = mapped_column(server_default="false")
    __tablename__ = "tasks"
    requirement: Mapped[str] = mapped_column(server_default="说明")
    delivery_id: Mapped[UUID | None] = mapped_column(ForeignKey("media_versions.id"), index=True)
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


class ProductionEvent(Base):
    """Append-only project activity. No raw request bodies, credentials or media paths."""

    __tablename__ = "production_events"
    __table_args__ = (Index("ix_activity_project", "project_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    by: Mapped[str]
    action: Mapped[str]
    target: Mapped[str]
    details: Mapped[dict] = mapped_column(JSONB)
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
    last_mcp_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_mcp_transport: Mapped[str | None]


class ApiReceipt(Base):
    __tablename__ = "api_receipts"
    key_id: Mapped[UUID] = mapped_column(ForeignKey("api_keys.id"), primary_key=True)
    request_id: Mapped[str] = mapped_column(primary_key=True)
    fingerprint: Mapped[str]
    result: Mapped[dict] = mapped_column(JSONB)
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Release(Base):
    """Immutable episode manifest. Changes to its standing are separate events."""

    __tablename__ = "releases"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="release_number"),
        UniqueConstraint("project_id", "signer_id", "request_id", name="release_request"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    board_id: Mapped[str] = mapped_column(ForeignKey("episodes.board_id"))
    number: Mapped[int]
    signer_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    request_id: Mapped[UUID]
    fingerprint: Mapped[str]
    digest: Mapped[str]
    manifest: Mapped[dict] = mapped_column(JSONB)
    count: Mapped[int]


class ReleaseSource(Base):
    __tablename__ = "release_sources"
    release_id: Mapped[UUID] = mapped_column(ForeignKey("releases.id", ondelete="CASCADE"), primary_key=True)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("media_versions.id"), primary_key=True, index=True)
    asset_id: Mapped[UUID] = mapped_column(ForeignKey("assets.id"), index=True)


class ReleaseEvent(Base):
    __tablename__ = "release_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    release_id: Mapped[UUID] = mapped_column(ForeignKey("releases.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    by: Mapped[str]
    action: Mapped[str]
    reason: Mapped[str]
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DeliveryBatch(Base):
    __tablename__ = "delivery_batches"
    __table_args__ = (
        UniqueConstraint("project_id", "actor_id", "request_id", name="one_batch_request"),
        Index("ix_batches_owner", "actor_id", "project_id", "created"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    request_id: Mapped[str]
    key_id: Mapped[UUID | None]
    fingerprint: Mapped[str]
    label: Mapped[str]
    items: Mapped[list] = mapped_column(JSONB)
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


class ReviewIssue(Base):
    """One blocking item anchored to the original note, even after a replacement."""

    __tablename__ = "review_issues"
    event_id: Mapped[int] = mapped_column(ForeignKey("review_events.id", ondelete="CASCADE"), primary_key=True)
    shot_id: Mapped[UUID] = mapped_column(ForeignKey("shots.id", ondelete="CASCADE"), index=True)
    direct: Mapped[bool]
    status: Mapped[str]
    history: Mapped[list] = mapped_column(JSONB)


class ExternalShare(Base):
    """Frozen guest projection. Bearer credentials are never part of a database dump."""

    __tablename__ = "external_shares"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"), index=True)
    by: Mapped[str]
    kind: Mapped[str]
    title: Mapped[str]
    recipient: Mapped[str]
    brief: Mapped[str]
    comment: Mapped[bool]
    download: Mapped[bool]
    items: Mapped[list] = mapped_column(JSONB)
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(server_default="")


class ExternalNote(Base):
    __tablename__ = "external_notes"
    __table_args__ = (UniqueConstraint("share_id", "request_id", name="guest_request_once"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    share_id: Mapped[UUID] = mapped_column(ForeignKey("external_shares.id", ondelete="CASCADE"), index=True)
    item: Mapped[UUID]
    request_id: Mapped[UUID]
    message: Mapped[str]
    time_ms: Mapped[int | None]
    drawing: Mapped[dict | None] = mapped_column(JSONB)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("review_events.id", ondelete="SET NULL"))
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Generation(Base):
    """One priced output, one immutable executor request after dispatch."""

    __tablename__ = "generation_jobs"
    __table_args__ = (
        UniqueConstraint("project_id", "creator_id", "request_id", "choice", name="generation_once"),
        UniqueConstraint("provider", "external_id", name="generation_order"),
        Index("generation_pending", "state", "wake", "created"),
        Index("generation_project", "project_id", "created"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    shot_id: Mapped[UUID] = mapped_column(ForeignKey("shots.id", ondelete="CASCADE"))
    creator_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    approver_id: Mapped[UUID | None] = mapped_column(ForeignKey("accounts.id"))
    request_id: Mapped[UUID]
    request_hash: Mapped[str]
    series: Mapped[UUID]
    choice: Mapped[int]
    stage: Mapped[str]
    parent_id: Mapped[UUID | None] = mapped_column(ForeignKey("generation_jobs.id"))
    retry_of: Mapped[UUID | None] = mapped_column(ForeignKey("generation_jobs.id"), unique=True)
    version_id: Mapped[UUID | None] = mapped_column(ForeignKey("media_versions.id", ondelete="SET NULL"), unique=True)
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revision: Mapped[int] = mapped_column(server_default="1")
    state: Mapped[str]
    detail: Mapped[str] = mapped_column(server_default="")
    config: Mapped[dict] = mapped_column(JSONB)
    inputs: Mapped[dict] = mapped_column(JSONB)
    fingerprint: Mapped[str]
    unit: Mapped[str]
    quote: Mapped[int | None] = mapped_column(BigInteger)
    actual: Mapped[int | None] = mapped_column(BigInteger)
    provider: Mapped[str]
    external_id: Mapped[str | None]
    expires: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_hash: Mapped[str | None]
    receipt: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    upload: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    checksum: Mapped[str] = mapped_column(server_default="")
    wake: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease: Mapped[UUID | None]
    history: Mapped[list] = mapped_column(JSONB, server_default="[]")


class ProductionFile(Base):
    """Additional originals. Never promoted to an approved media version by importing a file."""

    __tablename__ = "production_files"
    __table_args__ = (UniqueConstraint("project_id", "fingerprint", name="production_file_once"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    board_id: Mapped[str | None] = mapped_column(ForeignKey("episodes.board_id"))
    shot_id: Mapped[UUID | None] = mapped_column(ForeignKey("shots.id"), index=True)
    name: Mapped[str]
    label: Mapped[str]
    kind: Mapped[str]
    path: Mapped[str]
    checksum: Mapped[str]
    fingerprint: Mapped[str]
    byte_size: Mapped[int] = mapped_column(BigInteger)
    uploader_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
