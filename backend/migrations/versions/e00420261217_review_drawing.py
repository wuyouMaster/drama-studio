"""Version-scoped vector annotations on timed review events."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "e00420261217"
down_revision = "c00520261217"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("review_events", sa.Column("drawing", JSONB, nullable=True))


def downgrade():
    op.drop_column("review_events", "drawing")
