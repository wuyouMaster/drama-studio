"""project resources and video review

Revision ID: 031f90de6d16
Revises: 482b7ef68f31
Create Date: 2026-12-16 22:48:48.093482

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "031f90de6d16"
down_revision: str | Sequence[str] | None = "482b7ef68f31"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "resources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("code", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=False),
        sa.Column("continuity", sa.String(), nullable=False),
        sa.Column("archived", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("photos", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "code"),
    )
    op.create_table(
        "shot_resources",
        sa.Column("shot_id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("basis", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["resource_id"],
            ["resources.id"],
        ),
        sa.ForeignKeyConstraint(
            ["shot_id"],
            ["shots.id"],
        ),
        sa.PrimaryKeyConstraint("shot_id", "resource_id"),
    )
    op.create_table(
        "review_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("message", sa.String(), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("reviewer", sa.String(), nullable=False),
        sa.Column("owner", sa.String(), nullable=False),
        sa.Column("priority", sa.String(), nullable=False),
        sa.Column("time_ms", sa.Integer(), nullable=True),
        sa.Column("created", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["media_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_review_events_version_id"), "review_events", ["version_id"], unique=False)
    op.add_column("media_versions", sa.Column("review", sa.String(), nullable=True))
    op.add_column("media_versions", sa.Column("replaces", sa.Uuid(), nullable=True))
    op.execute("UPDATE media_versions SET review='待审核' WHERE slot='video'")
    op.create_unique_constraint("uq_replaced_version", "media_versions", ["replaces"])
    op.create_foreign_key("fk_replaced_version", "media_versions", "media_versions", ["replaces"], ["id"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("fk_replaced_version", "media_versions", type_="foreignkey")
    op.drop_constraint("uq_replaced_version", "media_versions", type_="unique")
    op.drop_column("media_versions", "replaces")
    op.drop_column("media_versions", "review")
    op.drop_index(op.f("ix_review_events_version_id"), table_name="review_events")
    op.drop_table("review_events")
    op.drop_table("shot_resources")
    op.drop_table("resources")
