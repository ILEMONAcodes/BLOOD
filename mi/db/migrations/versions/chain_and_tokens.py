"""Create chain and token tables."""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0001_chain_and_tokens"
down_revision = None
branch_labels = None
depends_on = None


def record_columns() -> tuple[sa.Column[Any], ...]:
    return (
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Numeric(), sa.CheckConstraint("confidence BETWEEN 0 AND 1"), nullable=False),
    )


def chain_columns() -> tuple[sa.Column[Any], ...]:
    return (
        sa.Column("signature", sa.Text(), nullable=False),
        sa.Column("instruction_index", sa.Integer(), sa.CheckConstraint("instruction_index >= 0"), nullable=False),
        sa.Column("inner_index", sa.Integer(), sa.CheckConstraint("inner_index >= 0")),
        sa.Column("slot", sa.BigInteger(), sa.CheckConstraint("slot >= 0"), nullable=False),
        sa.Column("wallet_address", sa.Text(), nullable=False),
        sa.Column("block_time", sa.DateTime(timezone=True)),
    )


def upgrade() -> None:
    op.create_table(
        "wallet_transactions",
        *record_columns(),
        *chain_columns(),
        sa.UniqueConstraint(
            "signature", "instruction_index", "inner_index",
            name="uq_wallet_transactions_event", postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_table(
        "tokens",
        *record_columns(),
        sa.Column("mint", sa.Text(), nullable=False),
        sa.Column("token_program", sa.Text()),
        sa.Column("decimals", sa.Integer(), sa.CheckConstraint("decimals BETWEEN 0 AND 255")),
        sa.UniqueConstraint("mint", name="uq_tokens_mint"),
    )
    op.create_table(
        "token_metadata",
        *record_columns(),
        sa.Column("token_id", sa.Uuid(), sa.ForeignKey("tokens.id"), nullable=False),
        sa.Column("name", sa.Text()),
        sa.Column("symbol", sa.Text()),
        sa.Column("uri", sa.Text()),
        sa.UniqueConstraint("token_id", "source", name="uq_token_metadata_token_source"),
    )
    op.create_table(
        "venues",
        *record_columns(),
        sa.Column("program_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.UniqueConstraint("program_id", name="uq_venues_program_id"),
    )
    op.create_table(
        "pools",
        *record_columns(),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("venue_id", sa.Uuid(), sa.ForeignKey("venues.id"), nullable=False),
        sa.Column("base_token_id", sa.Uuid(), sa.ForeignKey("tokens.id"), nullable=False),
        sa.Column("quote_token_id", sa.Uuid(), sa.ForeignKey("tokens.id"), nullable=False),
        sa.UniqueConstraint("address", name="uq_pools_address"),
        sa.CheckConstraint("base_token_id <> quote_token_id", name="ck_pools_distinct_tokens"),
    )
    op.create_table(
        "swaps",
        *record_columns(),
        *chain_columns(),
        sa.Column("pool_id", sa.Uuid(), sa.ForeignKey("pools.id"), nullable=False),
        sa.Column("side", sa.Text(), sa.CheckConstraint("side IN ('buy', 'sell')"), nullable=False),
        sa.Column(
            "base_amount", sa.Numeric(),
            sa.CheckConstraint("base_amount BETWEEN 1 AND 18446744073709551615 AND base_amount = trunc(base_amount)"),
            nullable=False,
        ),
        sa.Column(
            "quote_amount", sa.Numeric(),
            sa.CheckConstraint("quote_amount BETWEEN 1 AND 18446744073709551615 AND quote_amount = trunc(quote_amount)"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "signature", "instruction_index", "inner_index",
            name="uq_swaps_event", postgresql_nulls_not_distinct=True,
        ),
    )


def downgrade() -> None:
    op.drop_table("swaps")
    op.drop_table("pools")
    op.drop_table("venues")
    op.drop_table("token_metadata")
    op.drop_table("tokens")
    op.drop_table("wallet_transactions")
