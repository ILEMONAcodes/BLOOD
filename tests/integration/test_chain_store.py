import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from mi.core.config import Settings
from mi.db.connection import database_url
from mi.db.models import Pool, Swap, Token, TokenMetadata, Venue, WalletTransaction
from mi.db.repositories import insert_once


@asynccontextmanager
async def _test_session() -> AsyncIterator[AsyncSession]:
    settings = Settings.from_env({"DATABASE_URL": os.environ["TEST_DATABASE_URL"]})
    engine = create_async_engine(database_url(settings), hide_parameters=True)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                async with AsyncSession(connection) as session:
                    yield session
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


def test_chain_replay_preserves_top_level_and_inner_events() -> None:
    async def verify() -> None:
        prefix = uuid4().hex
        event = {
            "signature": f"{prefix}-signature",
            "instruction_index": 3,
            "slot": 123,
            "wallet_address": f"{prefix}-wallet",
            "block_time": datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=1))),
            "source": "test-fixture",
            "confidence": Decimal("0.875"),
        }

        async with _test_session() as session:
            first = await insert_once(session, WalletTransaction, **event)
            replay = await insert_once(session, WalletTransaction, **(event | {"slot": 124}))
            inner = await insert_once(session, WalletTransaction, **event, inner_index=0)
            assert first is not None
            assert replay is None
            assert inner is not None and inner != first
            assert await insert_once(session, WalletTransaction, **event, inner_index=0) is None
            assert await insert_once(session, WalletTransaction, **(event | {"instruction_index": 4})) is not None

            records = (await session.scalars(
                select(WalletTransaction).where(WalletTransaction.signature == event["signature"])
            )).all()
            assert len(records) == 3
            original = next(record for record in records if record.id == first)
            assert original.slot == 123
            assert original.inner_index is None
            assert original.confidence == Decimal("0.875")
            assert original.block_time == datetime(2025, 12, 31, 23, tzinfo=UTC)
            assert original.observed_at.utcoffset() == timedelta(0)

            with pytest.raises(StatementError) as error:
                await insert_once(session, WalletTransaction, **(event | {"confidence": 0.875}))
            assert isinstance(error.value.orig, TypeError)

    asyncio.run(verify())


def test_pool_migration_keeps_mint_identity_and_swaps_are_idempotent() -> None:
    async def verify() -> None:
        prefix = uuid4().hex
        provenance = {"source": "test-fixture", "confidence": Decimal("0.999")}
        mint = f"{prefix}-mint"

        async with _test_session() as session:
            token = await insert_once(session, Token, mint=mint, decimals=6, **provenance)
            quote = await insert_once(session, Token, mint=f"{prefix}-quote", **provenance)
            assert token is not None and quote is not None
            assert await insert_once(session, Token, mint=mint, decimals=9, **provenance) is None
            metadata = await insert_once(session, TokenMetadata, token_id=token, name="Test", **provenance)
            assert metadata is not None
            assert await insert_once(session, TokenMetadata, token_id=token, name="Replay", **provenance) is None

            pool_ids = []
            for index in range(2):
                venue = await insert_once(
                    session, Venue, program_id=f"{prefix}-program-{index}", name=f"Venue {index}", **provenance
                )
                pool = await insert_once(
                    session, Pool, address=f"{prefix}-pool-{index}", venue_id=venue,
                    base_token_id=token, quote_token_id=quote, **provenance,
                )
                assert venue is not None and pool is not None
                pool_ids.append(pool)

            migrated_pools = (await session.scalars(select(Pool).where(Pool.base_token_id == token))).all()
            assert {pool.id for pool in migrated_pools} == set(pool_ids)
            stored_token = await session.scalar(select(Token).where(Token.mint == mint))
            assert stored_token is not None and stored_token.id == token and stored_token.decimals == 6

            event = {
                "signature": f"{prefix}-swap",
                "instruction_index": 1,
                "slot": 123,
                "wallet_address": f"{prefix}-wallet",
                "pool_id": pool_ids[1],
                "side": "buy",
                "base_amount": 2**64 - 1,
                "quote_amount": 1001,
                **provenance,
            }
            first = await insert_once(session, Swap, **event)
            assert first is not None
            assert await insert_once(session, Swap, **(event | {"quote_amount": 2002})) is None
            stored_swap = await session.get(Swap, first)
            assert stored_swap is not None
            assert type(stored_swap.base_amount) is int and stored_swap.base_amount == 2**64 - 1
            assert stored_swap.quote_amount == 1001

            invalid = event | {"signature": f"{prefix}-invalid"}
            with pytest.raises(StatementError) as error:
                await insert_once(session, Swap, **(invalid | {"quote_amount": 1.5}))
            assert isinstance(error.value.orig, TypeError)

            with pytest.raises(IntegrityError):
                async with session.begin_nested():
                    await insert_once(session, Swap, **(invalid | {"base_amount": 2**64}))

    asyncio.run(verify())
