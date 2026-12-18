"""Production schedules, input selection, immutable delivery notes and batch receipts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "f2c6f77018e3"
down_revision = "72bc50e994af"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("shots", sa.Column("input_plan", JSONB, server_default="{}", nullable=False))
    op.add_column("shots", sa.Column("required", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("resources", sa.Column("published_photo", sa.String()))
    op.add_column("resources", sa.Column("publish_number", sa.Integer(), server_default="0", nullable=False))
    op.add_column("tasks", sa.Column("start_date", sa.Date()))
    op.add_column("tasks", sa.Column("prerequisites", JSONB, server_default="[]", nullable=False))
    op.add_column("tasks", sa.Column("prerequisite_stage", sa.String()))
    op.add_column("tasks", sa.Column("check_inputs", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("media_versions", sa.Column("origin", JSONB))
    op.add_column("media_versions", sa.Column("input_check", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_table(
        "delivery_batches",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project_id", sa.String(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("key_id", sa.Uuid()),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("items", JSONB, nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("project_id", "actor_id", "request_id", name="one_batch_request"),
    )
    op.create_index("ix_batches_owner", "delivery_batches", ["actor_id", "project_id", "created"])


def downgrade():
    op.drop_table("delivery_batches")
    for table, cols in {
        "media_versions": ["origin", "input_check"],
        "tasks": ["start_date", "prerequisites", "prerequisite_stage", "check_inputs"],
        "resources": ["published_photo", "publish_number"],
        "shots": ["input_plan", "required"],
    }.items():
        for name in cols:
            op.drop_column(table, name)
