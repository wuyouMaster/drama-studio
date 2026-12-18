"""Recipient-specific packages and review sheets with a separate external inbox."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "e00520261217"
down_revision = "e00420261217"
branch_labels = None
depends_on = None


def upgrade():
    # A full logical restore refreshes this view and invalidates existing grants
    # even with identical database names, OIDs and credential directories.
    op.execute("CREATE MATERIALIZED VIEW share_instance AS SELECT gen_random_uuid() AS id")
    op.create_table(
        "external_shares",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id", sa.String(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
        ),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False, index=True),
        sa.Column("by", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("recipient", sa.String(), nullable=False),
        sa.Column("brief", sa.String(), nullable=False),
        sa.Column("comment", sa.Boolean(), nullable=False),
        sa.Column("download", sa.Boolean(), nullable=False),
        sa.Column("items", JSONB, nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("revoked", sa.DateTime(timezone=True)),
        sa.Column("reason", sa.String(), server_default="", nullable=False),
    )
    op.create_table(
        "external_notes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "share_id", sa.Uuid(), sa.ForeignKey("external_shares.id", ondelete="CASCADE"), nullable=False, index=True
        ),
        sa.Column("item", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("message", sa.String(), nullable=False),
        sa.Column("time_ms", sa.Integer()),
        sa.Column("drawing", JSONB),
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("review_events.id", ondelete="SET NULL")),
        sa.Column("created", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("share_id", "request_id", name="guest_request_once"),
    )


def downgrade():
    op.execute("DROP MATERIALIZED VIEW share_instance")
    op.drop_table("external_notes")
    op.drop_table("external_shares")
