from datetime import datetime
from decimal import Decimal
from typing import ClassVar, TypedDict
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from mi.core.money import BaseUnits, parse_decimal


class IntegerAmount(TypeDecorator[int]):
    """Store an exact integer amount with room for unsigned on-chain balances."""

    impl = Numeric
    cache_ok = True

    def process_bind_param(self, value: int | None, dialect: Dialect) -> int | None:
        return None if value is None else BaseUnits(value)

    def process_result_value(self, value: Decimal | None, dialect: Dialect) -> int | None:
        return None if value is None else int(value)


class ExactDecimal(TypeDecorator[Decimal]):
    impl = Numeric
    cache_ok = True

    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> Decimal | None:
        return None if value is None else parse_decimal(value)


class Base(DeclarativeBase):
    pass


class ObservedRecord(Base):
    __abstract__ = True
    identity_constraint: ClassVar[str]

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    source: Mapped[str] = mapped_column(Text)
    confidence: Mapped[Decimal] = mapped_column(
        ExactDecimal, CheckConstraint("confidence BETWEEN 0 AND 1")
    )


class ChainEvent(ObservedRecord):
    __abstract__ = True

    signature: Mapped[str] = mapped_column(Text)
    instruction_index: Mapped[int] = mapped_column(CheckConstraint("instruction_index >= 0"))
    inner_index: Mapped[int | None] = mapped_column(CheckConstraint("inner_index >= 0"))
    slot: Mapped[int] = mapped_column(BigInteger, CheckConstraint("slot >= 0"))
    wallet_address: Mapped[str] = mapped_column(Text)
    block_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WalletTransaction(ChainEvent):
    __tablename__ = "wallet_transactions"
    identity_constraint = "uq_wallet_transactions_event"
    __table_args__ = (
        UniqueConstraint(
            "signature",
            "instruction_index",
            "inner_index",
            name=identity_constraint,
            postgresql_nulls_not_distinct=True,
        ),
    )


class Token(ObservedRecord):
    __tablename__ = "tokens"
    identity_constraint = "uq_tokens_mint"
    __table_args__ = (UniqueConstraint("mint", name=identity_constraint),)

    mint: Mapped[str] = mapped_column(Text)
    token_program: Mapped[str | None] = mapped_column(Text)
    decimals: Mapped[int | None] = mapped_column(CheckConstraint("decimals BETWEEN 0 AND 255"))


class TokenMetadata(ObservedRecord):
    __tablename__ = "token_metadata"
    identity_constraint = "uq_token_metadata_token_source"
    __table_args__ = (UniqueConstraint("token_id", "source", name=identity_constraint),)

    token_id: Mapped[UUID] = mapped_column(ForeignKey("tokens.id"))
    name: Mapped[str | None] = mapped_column(Text)
    symbol: Mapped[str | None] = mapped_column(Text)
    uri: Mapped[str | None] = mapped_column(Text)


class Venue(ObservedRecord):
    __tablename__ = "venues"
    identity_constraint = "uq_venues_program_id"
    __table_args__ = (UniqueConstraint("program_id", name=identity_constraint),)

    program_id: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)


class Pool(ObservedRecord):
    __tablename__ = "pools"
    identity_constraint = "uq_pools_address"
    __table_args__ = (
        UniqueConstraint("address", name=identity_constraint),
        CheckConstraint("base_token_id <> quote_token_id", name="ck_pools_distinct_tokens"),
    )

    address: Mapped[str] = mapped_column(Text)
    venue_id: Mapped[UUID] = mapped_column(ForeignKey("venues.id"))
    base_token_id: Mapped[UUID] = mapped_column(ForeignKey("tokens.id"))
    quote_token_id: Mapped[UUID] = mapped_column(ForeignKey("tokens.id"))


class Swap(ChainEvent):
    __tablename__ = "swaps"
    identity_constraint = "uq_swaps_event"
    __table_args__ = (
        UniqueConstraint(
            "signature",
            "instruction_index",
            "inner_index",
            name=identity_constraint,
            postgresql_nulls_not_distinct=True,
        ),
    )

    pool_id: Mapped[UUID] = mapped_column(ForeignKey("pools.id"))
    side: Mapped[str] = mapped_column(Text, CheckConstraint("side IN ('buy', 'sell')"))
    base_amount: Mapped[int] = mapped_column(
        IntegerAmount,
        CheckConstraint("base_amount BETWEEN 1 AND 18446744073709551615 AND base_amount = trunc(base_amount)"),
    )
    quote_amount: Mapped[int] = mapped_column(
        IntegerAmount,
        CheckConstraint("quote_amount BETWEEN 1 AND 18446744073709551615 AND quote_amount = trunc(quote_amount)"),
    )


class TokenSnapshot(ObservedRecord):
    __abstract__ = True

    token_id: Mapped[UUID] = mapped_column(ForeignKey("tokens.id"))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LiquiditySnapshot(TokenSnapshot):
    __tablename__ = "liquidity_snapshots"
    identity_constraint = "uq_liquidity_snapshots_tick"
    __table_args__ = (UniqueConstraint("token_id", "scheduled_at", name=identity_constraint),)

    provider_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    liquidity_usd: Mapped[Decimal | None] = mapped_column(ExactDecimal, CheckConstraint("liquidity_usd >= 0"))


class HolderSnapshot(TokenSnapshot):
    __tablename__ = "holder_snapshots"
    identity_constraint = "uq_holder_snapshots_tick"
    __table_args__ = (UniqueConstraint("token_id", "scheduled_at", name=identity_constraint),)

    provider_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    holder_count: Mapped[int | None] = mapped_column(BigInteger, CheckConstraint("holder_count >= 0"))
    top_holders_pct: Mapped[Decimal | None] = mapped_column(
        ExactDecimal, CheckConstraint("top_holders_pct BETWEEN 0 AND 100"),
    )


class QuoteSnapshot(TokenSnapshot):
    __tablename__ = "quote_snapshots"
    identity_constraint = "uq_quote_snapshots_tick"
    __table_args__ = (
        UniqueConstraint("token_id", "scheduled_at", name=identity_constraint),
        CheckConstraint("status IN ('buildable', 'route_only', 'unbuildable', 'unavailable')"),
        CheckConstraint("input_amount BETWEEN 1 AND 18446744073709551615 AND input_amount = trunc(input_amount)"),
        CheckConstraint("out_amount BETWEEN 1 AND 18446744073709551615 AND out_amount = trunc(out_amount)"),
        CheckConstraint("min_out_amount BETWEEN 1 AND out_amount AND min_out_amount = trunc(min_out_amount)"),
        CheckConstraint("slippage_bps BETWEEN 0 AND 10000"),
    )

    input_amount: Mapped[int] = mapped_column(IntegerAmount)
    taker: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    out_amount: Mapped[int | None] = mapped_column(IntegerAmount)
    min_out_amount: Mapped[int | None] = mapped_column(IntegerAmount)
    slippage_bps: Mapped[int | None]
    price_impact_pct: Mapped[Decimal | None] = mapped_column(ExactDecimal)


class BuyBreaker(Base):
    __tablename__ = "buy_breaker"
    __table_args__ = (
        CheckConstraint("id = 1"),
        CheckConstraint("state IN ('NORMAL', 'PAUSED', 'KILLED', 'HALTED')"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    state: Mapped[str] = mapped_column(Text)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    source: Mapped[str] = mapped_column(Text)
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger)


class TelegramCommand(Base):
    __tablename__ = "telegram_commands"

    bot_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    update_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    command: Mapped[str] = mapped_column(Text)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class Wallet(ObservedRecord):
    __tablename__ = "wallets"
    identity_constraint = "uq_wallets_address"
    __table_args__ = (UniqueConstraint("address", name=identity_constraint),)

    address: Mapped[str] = mapped_column(Text)


class WalletCandidateSource(ObservedRecord):
    __tablename__ = "wallet_candidate_sources"
    identity_constraint = "uq_wallet_candidate_sources_evidence"
    __table_args__ = (
        UniqueConstraint(
            "wallet_id", "source", "swap_id", "reference",
            name=identity_constraint, postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "(source = 'helius_finalized_swap' AND swap_id IS NOT NULL AND reference IS NULL) OR "
            "(source = 'public_leaderboard' AND swap_id IS NULL AND length(reference) > 0 "
            "AND reference IS NOT NULL AND confidence = 0)",
            name="ck_wallet_candidate_source_evidence",
        ),
    )

    wallet_id: Mapped[UUID] = mapped_column(ForeignKey("wallets.id"))
    swap_id: Mapped[UUID | None] = mapped_column(ForeignKey("swaps.id"))
    reference: Mapped[str | None] = mapped_column(Text)


class PendingWalletSignature(TypedDict):
    signature: str
    slot: int
    failed: bool
    transaction_index: int | None


class WalletBackfill(ObservedRecord):
    __tablename__ = "wallet_backfills"
    identity_constraint = "uq_wallet_backfills_window"
    __table_args__ = (
        UniqueConstraint("wallet_id", "start_slot", "end_slot", name=identity_constraint),
        CheckConstraint("start_slot >= 0 AND end_slot >= start_slot"),
        CheckConstraint("status IN ('partial', 'uncertain', 'complete')"),
        CheckConstraint("(before_signature IS NULL) = (before_slot IS NULL)"),
    )

    wallet_id: Mapped[UUID] = mapped_column(ForeignKey("wallets.id"))
    start_slot: Mapped[int] = mapped_column(BigInteger)
    end_slot: Mapped[int] = mapped_column(BigInteger)
    before_signature: Mapped[str | None] = mapped_column(Text)
    before_slot: Mapped[int | None] = mapped_column(BigInteger)
    pending: Mapped[list[PendingWalletSignature]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    reached_lower_bound: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'partial'"))
    reason: Mapped[str | None] = mapped_column(Text)


class WalletHistoryTransaction(ObservedRecord):
    __tablename__ = "wallet_history_transactions"
    identity_constraint = "uq_wallet_history_transactions_signature"
    __table_args__ = (
        UniqueConstraint("wallet_id", "signature", name=identity_constraint),
        CheckConstraint("slot >= 0"),
        CheckConstraint("transaction_index >= 0"),
    )

    wallet_id: Mapped[UUID] = mapped_column(ForeignKey("wallets.id"))
    signature: Mapped[str] = mapped_column(Text)
    slot: Mapped[int] = mapped_column(BigInteger)
    failed: Mapped[bool] = mapped_column(Boolean)
    transaction_index: Mapped[int | None] = mapped_column(BigInteger)
    payload_json: Mapped[str] = mapped_column(Text)


class WalletScore(ObservedRecord):
    __tablename__ = "wallet_scores"
    identity_constraint = "uq_wallet_scores_result"
    __table_args__ = (
        UniqueConstraint("wallet_id", "formula_version", "result_digest", name=identity_constraint),
        CheckConstraint("start_slot >= 0 AND end_slot >= start_slot"),
        CheckConstraint("score BETWEEN 0 AND 100"),
    )

    wallet_id: Mapped[UUID] = mapped_column(ForeignKey("wallets.id"))
    start_slot: Mapped[int] = mapped_column(BigInteger)
    end_slot: Mapped[int] = mapped_column(BigInteger)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    formula_version: Mapped[str] = mapped_column(Text)
    result_digest: Mapped[str] = mapped_column(Text)
    score: Mapped[Decimal | None] = mapped_column(ExactDecimal)
    report: Mapped[dict[str, object]] = mapped_column(JSONB)


class WalletClusterRun(ObservedRecord):
    __tablename__ = "wallet_cluster_runs"
    identity_constraint = "uq_wallet_cluster_runs_result"
    __table_args__ = (
        UniqueConstraint("rule_version", "result_digest", name=identity_constraint),
        CheckConstraint("start_slot >= 0 AND end_slot >= start_slot"),
    )

    start_slot: Mapped[int] = mapped_column(BigInteger)
    end_slot: Mapped[int] = mapped_column(BigInteger)
    rule_version: Mapped[str] = mapped_column(Text)
    result_digest: Mapped[str] = mapped_column(Text)
    report: Mapped[dict[str, object]] = mapped_column(JSONB)


class WalletFeedObservation(ObservedRecord):
    __tablename__ = "wallet_feed_observations"
    identity_constraint = "uq_wallet_feed_stream_entry"
    __table_args__ = (
        UniqueConstraint("stream_key", "entry_id", name=identity_constraint),
        CheckConstraint("status IN ('processed', 'rejected')"),
        CheckConstraint("status <> 'processed' OR (signature IS NOT NULL AND slot IS NOT NULL AND slot >= 0 AND payload_json IS NOT NULL)"),
    )

    stream_key: Mapped[str] = mapped_column(Text)
    entry_id: Mapped[str] = mapped_column(Text)
    signature: Mapped[str | None] = mapped_column(Text)
    slot: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[str | None] = mapped_column(Text)
    issues: Mapped[list[str]] = mapped_column(JSONB)


class WalletActivity(ObservedRecord):
    __tablename__ = "wallet_activity"
    identity_constraint = "uq_wallet_activity_swap"
    __table_args__ = (
        UniqueConstraint("swap_id", name=identity_constraint),
        CheckConstraint("kind IN ('buy', 'add', 'partial_exit', 'exit_observed_accounts', 'unusual')"),
        CheckConstraint("token_amount > 0 AND token_amount = trunc(token_amount)"),
        CheckConstraint("quote_lamports > 0 AND quote_lamports = trunc(quote_lamports)"),
        CheckConstraint("price_lamports_per_unit > 0"),
    )

    wallet_id: Mapped[UUID] = mapped_column(ForeignKey("wallets.id"), index=True)
    swap_id: Mapped[UUID] = mapped_column(ForeignKey("swaps.id"))
    kind: Mapped[str] = mapped_column(Text)
    token_amount: Mapped[int] = mapped_column(IntegerAmount)
    quote_lamports: Mapped[int | None] = mapped_column(IntegerAmount)
    price_lamports_per_unit: Mapped[Decimal | None] = mapped_column(ExactDecimal)
    reason: Mapped[str | None] = mapped_column(Text)
