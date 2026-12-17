"""Mark the single optional demo without reserving a project name."""

import sqlalchemy as sa
from alembic import op

revision = "698cfc317846"
down_revision = "3df4a8da8cf4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("is_demo", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_index("one_demo_project", "projects", ["is_demo"], unique=True, postgresql_where=sa.text("is_demo"))


def downgrade() -> None:
    op.drop_index("one_demo_project", table_name="projects")
    op.drop_column("projects", "is_demo")
