"""Track individual blockers without reclassifying existing review notes."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "c00120261217"
down_revision = "f2c6f77018e3"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "review_issues",
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("review_events.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("shot_id", sa.Uuid(), sa.ForeignKey("shots.id", ondelete="CASCADE"), nullable=False),
        sa.Column("direct", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("history", JSONB, nullable=False),
    )
    op.create_index("ix_review_issues_shot_id", "review_issues", ["shot_id"])


def downgrade():
    op.drop_table("review_issues")
