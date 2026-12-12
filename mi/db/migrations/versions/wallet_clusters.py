"""Store immutable wallet clustering evidence and group evaluations."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from mi.db.migrations.versions.chain_and_tokens import record_columns

revision = "0007_wallet_clusters"
down_revision = "0006_wallet_scores"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wallet_cluster_runs",
        *record_columns(),
        sa.Column("start_slot", sa.BigInteger(), nullable=False),
        sa.Column("end_slot", sa.BigInteger(), nullable=False),
        sa.Column("rule_version", sa.Text(), nullable=False),
        sa.Column("result_digest", sa.Text(), nullable=False),
        sa.Column("report", JSONB(), nullable=False),
        sa.UniqueConstraint("rule_version", "result_digest", name="uq_wallet_cluster_runs_result"),
        sa.CheckConstraint("start_slot >= 0 AND end_slot >= start_slot"),
    )


def downgrade() -> None:
    op.drop_table("wallet_cluster_runs")
