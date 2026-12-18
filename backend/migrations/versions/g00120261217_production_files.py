"""Additional project, episode and shot production files."""

import sqlalchemy as sa
from alembic import op

revision = "g00120261217"
down_revision = "f00220261217"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "production_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project_id", sa.String(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("board_id", sa.String(), sa.ForeignKey("episodes.board_id")),
        sa.Column("shot_id", sa.Uuid(), sa.ForeignKey("shots.id")),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("checksum", sa.String(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column("uploader_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("project_id", "fingerprint", name="production_file_once"),
    )
    op.create_index("ix_production_files_shot_id", "production_files", ["shot_id"])


def downgrade():
    op.drop_table("production_files")
