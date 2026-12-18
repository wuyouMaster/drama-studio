"""Per-project AI generation budgets and charge history in integer minor units."""

import sqlalchemy as sa
from alembic import op

revision = "f00120261217"
down_revision = "e00520261217"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "generation_budgets",
        sa.Column("project_id", sa.String(), sa.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("unit", sa.String(), primary_key=True),
        sa.Column("cap", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint("unit IN ('USD','CNY','POINTS')", name="generation_unit"),
        sa.CheckConstraint("cap BETWEEN 0 AND 1000000000000 AND revision >= 0", name="generation_cap"),
    )
    op.create_table(
        "generation_charges",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("unit", sa.String(), nullable=False),
        sa.Column("quoted", sa.BigInteger(), nullable=False),
        sa.Column("reported", sa.BigInteger()),
        sa.Column("actual", sa.BigInteger()),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("external_id", sa.String(), server_default="", nullable=False),
        sa.Column("approved_by", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("reviewed_by", sa.Uuid(), sa.ForeignKey("accounts.id")),
        sa.Column("reason", sa.String(), server_default="", nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id", "unit"], ["generation_budgets.project_id", "generation_budgets.unit"], ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "quoted BETWEEN 0 AND 1000000000000 AND actual BETWEEN 0 AND 1000000000000 AND reported BETWEEN 0 AND 1000000000000",
            name="generation_amounts",
        ),
        sa.CheckConstraint(
            "(status IN ('已预留','已释放') AND actual IS NULL AND reported IS NULL)"
            " OR (status='待核账' AND ((actual IS NULL AND reported IS NULL)"
            " OR (actual IS NOT NULL AND reported IS NOT NULL AND reported=actual AND actual<>quoted)))"
            " OR (status='已结算' AND actual IS NOT NULL)",
            name="generation_state",
        ),
    )
    op.create_index("generation_totals", "generation_charges", ["project_id", "unit", "status"])
    op.create_index("generation_history", "generation_charges", ["project_id", "job_id", "id"])
    op.create_index(
        "one_generation_charge",
        "generation_charges",
        ["project_id", "job_id"],
        unique=True,
        postgresql_where=sa.text("status <> '已释放'"),
    )


def downgrade():
    op.drop_table("generation_charges")
    op.drop_table("generation_budgets")
