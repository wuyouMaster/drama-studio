"""Priced generation requests and task-scoped receipts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "f00220261217"
down_revision = "f00120261217"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "generation_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("shot_id", sa.Uuid(), nullable=False),
        sa.Column("creator_id", sa.Uuid(), nullable=False),
        sa.Column("approver_id", sa.Uuid(), nullable=True),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("request_hash", sa.String(), nullable=False),
        sa.Column("series", sa.Uuid(), nullable=False),
        sa.Column("choice", sa.Integer(), nullable=False),
        sa.Column("stage", sa.String(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("retry_of", sa.Uuid(), nullable=True),
        sa.Column("version_id", sa.Uuid(), nullable=True),
        sa.Column("created", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("detail", sa.String(), server_default="", nullable=False),
        sa.Column("config", JSONB, nullable=False),
        sa.Column("inputs", JSONB, nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("unit", sa.String(), nullable=False),
        sa.Column("quote", sa.BigInteger(), nullable=True),
        sa.Column("actual", sa.BigInteger(), nullable=True),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("external_id", sa.String(), nullable=True),
        sa.Column("expires", sa.DateTime(timezone=True), nullable=True),
        sa.Column("token_hash", sa.String(), nullable=True),
        sa.Column("receipt", JSONB, server_default="{}", nullable=False),
        sa.Column("upload", JSONB, server_default="{}", nullable=False),
        sa.Column("checksum", sa.String(), server_default="", nullable=False),
        sa.Column("wake", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease", sa.Uuid(), nullable=True),
        sa.Column("history", JSONB, server_default="[]", nullable=False),
        sa.ForeignKeyConstraint(
            ["approver_id"],
            ["accounts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["creator_id"],
            ["accounts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["generation_jobs.id"],
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["retry_of"],
            ["generation_jobs.id"],
        ),
        sa.ForeignKeyConstraint(["shot_id"], ["shots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["version_id"], ["media_versions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "creator_id", "request_id", "choice", name="generation_once"),
        sa.UniqueConstraint("provider", "external_id", name="generation_order"),
        sa.UniqueConstraint("retry_of"),
        sa.UniqueConstraint("version_id"),
    )
    op.create_index("generation_pending", "generation_jobs", ["state", "wake", "created"], unique=False)
    op.create_index("generation_project", "generation_jobs", ["project_id", "created"], unique=False)


def downgrade():
    op.drop_table("generation_jobs")
