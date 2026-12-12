"""Archive processed ingest entries and monitored wallet activity."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from mi.db.migrations.versions.chain_and_tokens import record_columns

revision = "0008_wallet_monitor"
down_revision = "0007_wallet_clusters"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wallet_feed_observations",
        *record_columns(),
        sa.Column("stream_key", sa.Text(), nullable=False),
        sa.Column("entry_id", sa.Text(), nullable=False),
        sa.Column("signature", sa.Text()),
        sa.Column("slot", sa.BigInteger()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("payload_json", sa.Text()),
        sa.Column("issues", JSONB(), nullable=False),
        sa.UniqueConstraint("stream_key", "entry_id", name="uq_wallet_feed_stream_entry"),
        sa.CheckConstraint("status IN ('processed', 'rejected')"),
        sa.CheckConstraint("status <> 'processed' OR (signature IS NOT NULL AND slot IS NOT NULL AND slot >= 0 AND payload_json IS NOT NULL)"),
    )
    op.create_table(
        "wallet_activity",
        *record_columns(),
        sa.Column("wallet_id", sa.Uuid(), sa.ForeignKey("wallets.id"), nullable=False),
        sa.Column("swap_id", sa.Uuid(), sa.ForeignKey("swaps.id"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("token_amount", sa.Numeric(), nullable=False),
        sa.Column("quote_lamports", sa.Numeric()),
        sa.Column("price_lamports_per_unit", sa.Numeric()),
        sa.Column("reason", sa.Text()),
        sa.UniqueConstraint("swap_id", name="uq_wallet_activity_swap"),
        sa.CheckConstraint("kind IN ('buy', 'add', 'partial_exit', 'exit_observed_accounts', 'unusual')"),
        sa.CheckConstraint("token_amount > 0 AND token_amount = trunc(token_amount)"),
        sa.CheckConstraint("quote_lamports > 0 AND quote_lamports = trunc(quote_lamports)"),
        sa.CheckConstraint("price_lamports_per_unit > 0"),
    )
    op.create_index("ix_wallet_activity_wallet_id", "wallet_activity", ["wallet_id"])


def downgrade() -> None:
    op.drop_index("ix_wallet_activity_wallet_id", table_name="wallet_activity")
    op.drop_table("wallet_activity")
    op.drop_table("wallet_feed_observations")
