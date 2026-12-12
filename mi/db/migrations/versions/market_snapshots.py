"""Add append-only token liquidity, holder, and quote snapshots."""

from typing import Any

import sqlalchemy as sa
from alembic import op

from mi.db.migrations.versions.chain_and_tokens import record_columns

revision = "0002_market_snapshots"
down_revision = "0001_chain_and_tokens"
branch_labels = None
depends_on = None


def snapshot_columns() -> tuple[sa.Column[Any], ...]:
    return (
        *record_columns(),
        sa.Column("token_id", sa.Uuid(), sa.ForeignKey("tokens.id"), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
    )


def upgrade() -> None:
    op.create_table(
        "liquidity_snapshots",
        *snapshot_columns(),
        sa.Column("provider_updated_at", sa.DateTime(timezone=True)),
        sa.Column("liquidity_usd", sa.Numeric(), sa.CheckConstraint("liquidity_usd >= 0")),
        sa.UniqueConstraint("token_id", "scheduled_at", name="uq_liquidity_snapshots_tick"),
    )
    op.create_table(
        "holder_snapshots",
        *snapshot_columns(),
        sa.Column("provider_updated_at", sa.DateTime(timezone=True)),
        sa.Column("holder_count", sa.BigInteger(), sa.CheckConstraint("holder_count >= 0")),
        sa.Column("top_holders_pct", sa.Numeric(), sa.CheckConstraint("top_holders_pct BETWEEN 0 AND 100")),
        sa.UniqueConstraint("token_id", "scheduled_at", name="uq_holder_snapshots_tick"),
    )
    op.create_table(
        "quote_snapshots",
        *snapshot_columns(),
        sa.Column("input_amount", sa.Numeric(), nullable=False),
        sa.Column("taker", sa.Text()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("out_amount", sa.Numeric()),
        sa.Column("min_out_amount", sa.Numeric()),
        sa.Column("slippage_bps", sa.Integer()),
        sa.Column("price_impact_pct", sa.Numeric()),
        sa.UniqueConstraint("token_id", "scheduled_at", name="uq_quote_snapshots_tick"),
        sa.CheckConstraint("status IN ('buildable', 'route_only', 'unbuildable', 'unavailable')"),
        sa.CheckConstraint("input_amount BETWEEN 1 AND 18446744073709551615 AND input_amount = trunc(input_amount)"),
        sa.CheckConstraint("out_amount BETWEEN 1 AND 18446744073709551615 AND out_amount = trunc(out_amount)"),
        sa.CheckConstraint("min_out_amount BETWEEN 1 AND out_amount AND min_out_amount = trunc(min_out_amount)"),
        sa.CheckConstraint("slippage_bps BETWEEN 0 AND 10000"),
    )


def downgrade() -> None:
    op.drop_table("quote_snapshots")
    op.drop_table("holder_snapshots")
    op.drop_table("liquidity_snapshots")
