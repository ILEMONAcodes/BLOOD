"""Store immutable wallet score evaluations with their formula version."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from mi.db.migrations.versions.chain_and_tokens import record_columns

revision = "0006_wallet_scores"
down_revision = "0005_wallet_backfill"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wallet_scores",
        *record_columns(),
        sa.Column("wallet_id", sa.Uuid(), sa.ForeignKey("wallets.id"), nullable=False),
        sa.Column("start_slot", sa.BigInteger(), nullable=False),
        sa.Column("end_slot", sa.BigInteger(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("formula_version", sa.Text(), nullable=False),
        sa.Column("result_digest", sa.Text(), nullable=False),
        sa.Column("score", sa.Numeric()),
        sa.Column("report", JSONB(), nullable=False),
        sa.UniqueConstraint("wallet_id", "formula_version", "result_digest", name="uq_wallet_scores_result"),
        sa.CheckConstraint("start_slot >= 0 AND end_slot >= start_slot"),
        sa.CheckConstraint("score BETWEEN 0 AND 100"),
    )


def downgrade() -> None:
    op.drop_table("wallet_scores")
