"""Store bounded wallet backfill checkpoints and finalized transaction evidence."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from mi.db.migrations.versions.chain_and_tokens import record_columns

revision = "0005_wallet_backfill"
down_revision = "0004_wallet_candidates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wallet_backfills",
        *record_columns(),
        sa.Column("wallet_id", sa.Uuid(), sa.ForeignKey("wallets.id"), nullable=False),
        sa.Column("start_slot", sa.BigInteger(), nullable=False),
        sa.Column("end_slot", sa.BigInteger(), nullable=False),
        sa.Column("before_signature", sa.Text()),
        sa.Column("before_slot", sa.BigInteger()),
        sa.Column("pending", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("reached_lower_bound", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'partial'")),
        sa.Column("reason", sa.Text()),
        sa.UniqueConstraint("wallet_id", "start_slot", "end_slot", name="uq_wallet_backfills_window"),
        sa.CheckConstraint("start_slot >= 0 AND end_slot >= start_slot"),
        sa.CheckConstraint("status IN ('partial', 'uncertain', 'complete')"),
        sa.CheckConstraint("(before_signature IS NULL) = (before_slot IS NULL)"),
    )
    op.create_table(
        "wallet_history_transactions",
        *record_columns(),
        sa.Column("wallet_id", sa.Uuid(), sa.ForeignKey("wallets.id"), nullable=False),
        sa.Column("signature", sa.Text(), nullable=False),
        sa.Column("slot", sa.BigInteger(), nullable=False),
        sa.Column("failed", sa.Boolean(), nullable=False),
        sa.Column("transaction_index", sa.BigInteger()),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.UniqueConstraint("wallet_id", "signature", name="uq_wallet_history_transactions_signature"),
        sa.CheckConstraint("slot >= 0"),
        sa.CheckConstraint("transaction_index >= 0"),
    )


def downgrade() -> None:
    op.drop_table("wallet_history_transactions")
    op.drop_table("wallet_backfills")
