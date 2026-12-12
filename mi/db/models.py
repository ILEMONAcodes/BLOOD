from datetime import datetime
from decimal import Decimal
from typing import ClassVar
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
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
