"""Track the most recent MCP tool activity without changing existing project keys."""

import sqlalchemy as sa
from alembic import op

revision = "h00120261218"
down_revision = "g00120261217"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("api_keys", sa.Column("last_mcp_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("api_keys", sa.Column("last_mcp_transport", sa.String(), nullable=True))


def downgrade():
    op.drop_column("api_keys", "last_mcp_transport")
    op.drop_column("api_keys", "last_mcp_at")
