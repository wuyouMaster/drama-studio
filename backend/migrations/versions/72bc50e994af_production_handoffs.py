"""Per-shot revisions, review receipts, delivery assignments and production history."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "72bc50e994af"
down_revision = "698cfc317846"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("shots", sa.Column("revision", sa.Integer(), server_default="1", nullable=False))
    op.add_column("media_versions", sa.Column("duration_ms", sa.BigInteger()))
    op.add_column("review_events", sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id")))
    op.add_column("review_events", sa.Column("request_id", sa.Uuid()))
    op.create_unique_constraint("review_request_once", "review_events", ["actor_id", "request_id"])
    op.add_column("members", sa.Column("can_sign", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("tasks", sa.Column("requirement", sa.String(), nullable=False, server_default="说明"))
    op.add_column("tasks", sa.Column("delivery_id", sa.Uuid(), sa.ForeignKey("media_versions.id")))
    op.create_index("ix_tasks_delivery_id", "tasks", ["delivery_id"])
    # Do not invent old submissions from the currently selected video.
    op.execute("UPDATE tasks SET requirement='视频' WHERE stage='视频' AND version_id IS NULL")
    op.create_table(
        "production_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.String(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("by", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("target", sa.String(), nullable=False),
        sa.Column("details", JSONB(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_activity_project", "production_events", ["project_id", "id"])


def downgrade():
    # Application rollback should keep this additive schema, including all evidence.
    op.drop_table("production_events")
    op.drop_column("tasks", "delivery_id")
    op.drop_column("tasks", "requirement")
    op.drop_column("members", "can_sign")
    op.drop_constraint("review_request_once", "review_events", type_="unique")
    op.drop_column("review_events", "request_id")
    op.drop_column("review_events", "actor_id")
    op.drop_column("media_versions", "duration_ms")
    op.drop_column("shots", "revision")
