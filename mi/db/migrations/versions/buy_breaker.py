"""Add the durable buy breaker and Telegram command receipts."""

import sqlalchemy as sa
from alembic import op

revision = "0003_buy_breaker"
down_revision = "0002_market_snapshots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    breaker = op.create_table(
        "buy_breaker",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger()),
        sa.CheckConstraint("id = 1"),
        sa.CheckConstraint("state IN ('NORMAL', 'PAUSED', 'KILLED', 'HALTED')"),
    )
    op.bulk_insert(breaker, [{"id": 1, "state": "NORMAL", "source": "migration"}])
    op.create_table(
        "telegram_commands",
        sa.Column("bot_id", sa.BigInteger(), primary_key=True),
        sa.Column("update_id", sa.BigInteger(), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("command", sa.Text(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )


def downgrade() -> None:
    op.drop_table("telegram_commands")
    op.drop_table("buy_breaker")
