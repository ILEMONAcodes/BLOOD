"""Store wallet candidates and their discovery evidence."""

import sqlalchemy as sa
from alembic import op

from mi.db.migrations.versions.chain_and_tokens import record_columns

revision = "0004_wallet_candidates"
down_revision = "0003_buy_breaker"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wallets",
        *record_columns(),
        sa.Column("address", sa.Text(), nullable=False),
        sa.UniqueConstraint("address", name="uq_wallets_address"),
    )
    op.create_table(
        "wallet_candidate_sources",
        *record_columns(),
        sa.Column("wallet_id", sa.Uuid(), sa.ForeignKey("wallets.id"), nullable=False),
        sa.Column("swap_id", sa.Uuid(), sa.ForeignKey("swaps.id")),
        sa.Column("reference", sa.Text()),
        sa.UniqueConstraint(
            "wallet_id", "source", "swap_id", "reference",
            name="uq_wallet_candidate_sources_evidence", postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(
            "(source = 'helius_finalized_swap' AND swap_id IS NOT NULL AND reference IS NULL) OR "
            "(source = 'public_leaderboard' AND swap_id IS NULL AND length(reference) > 0 "
            "AND reference IS NOT NULL AND confidence = 0)",
            name="ck_wallet_candidate_source_evidence",
        ),
    )


def downgrade() -> None:
    op.drop_table("wallet_candidate_sources")
    op.drop_table("wallets")
