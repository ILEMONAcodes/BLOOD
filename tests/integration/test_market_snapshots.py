import asyncio
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mi.core.config import Settings
from mi.db.connection import database_url
from mi.db.models import HolderSnapshot, LiquiditySnapshot, QuoteSnapshot
from mi.decode.pump_layouts import WRAPPED_SOL
from mi.market.recorder import audit_window, record_tick
from mi.providers.jupiter import JupiterMarket

_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
_TAKER = "11111111111111111111111111111111"
_INTERVAL = timedelta(minutes=5)
_START = datetime(2026, 12, 12, tzinfo=UTC)
_SIZE = 2**64 - 1


def test_snapshots_are_exact_append_only_and_auditable() -> None:
    async def verify() -> None:
        settings = Settings.from_env({"DATABASE_URL": os.environ["TEST_DATABASE_URL"]})
        engine = create_async_engine(database_url(settings), hide_parameters=True)
        request_count = 0
        observed_at = _START + timedelta(seconds=5)
        metrics_updated_at = _START

        def fixture(request: httpx.Request) -> httpx.Response:
            nonlocal request_count
            request_count += 1
            assert request.method == "GET" and request.headers["x-api-key"] == "fixture-key"
            assert request.url.host == "api.jup.ag"
            if request.url.path == "/tokens/v2/search":
                assert request.url.params["query"] == _MINT
                return httpx.Response(200, text=(
                    '[{"id":"other","liquidity":99},'
                    f'{{"id":"{_MINT}","liquidity":1250.1234567890123456789,'
                    f'"holderCount":81,"audit":{{"topHoldersPercentage":12.5}},'
                    f'"updatedAt":"{metrics_updated_at.isoformat()}"}}]'
                ))

            assert request.url.path == "/swap/v2/order"
            assert request.url.params == httpx.QueryParams({
                "inputMint": _MINT, "outputMint": WRAPPED_SOL, "amount": str(_SIZE),
                "taker": _TAKER, "swapMode": "ExactIn",
            })
            if request_count == 6:
                return httpx.Response(429, json={"message": "fixture-key"})
            return httpx.Response(200, json={
                "inputMint": _MINT, "outputMint": WRAPPED_SOL, "inAmount": str(_SIZE),
                "outAmount": "12345", "otherAmountThreshold": "12000", "swapMode": "ExactIn",
                "slippageBps": 100, "priceImpact": -1, "routePlan": [{"swapInfo": {}}],
                "taker": _TAKER, "transaction": "fixture-unsigned-transaction",
            })

        try:
            async with engine.connect() as connection, connection.begin() as transaction:
                sessions = async_sessionmaker(connection, join_transaction_mode="create_savepoint")
                async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as http:
                    market = JupiterMarket(http, SecretStr("fixture-key"))
                    await record_tick(sessions, market, _MINT, _SIZE, _TAKER, _START, clock=lambda: observed_at)
                    await record_tick(sessions, market, _MINT, _SIZE, _TAKER, _START, clock=lambda: observed_at)
                    assert request_count == 2

                    # Fresh quote, but stale holder/liquidity data.
                    second = _START + _INTERVAL
                    observed_at = second + timedelta(seconds=5)
                    await record_tick(sessions, market, _MINT, _SIZE, _TAKER, second, clock=lambda: observed_at)

                    # Fresh metrics, but provider throttles the sell quote.
                    third = second + _INTERVAL
                    metrics_updated_at = third
                    observed_at = third + timedelta(seconds=5)
                    await record_tick(sessions, market, _MINT, _SIZE, _TAKER, third, clock=lambda: observed_at)

                async with sessions() as session:
                    liquidity = (await session.scalars(select(LiquiditySnapshot))).all()
                    holders = (await session.scalars(select(HolderSnapshot))).all()
                    quotes = (await session.scalars(select(QuoteSnapshot).order_by(QuoteSnapshot.scheduled_at))).all()
                    assert len(liquidity) == len(holders) == len(quotes) == 3
                    assert all(row.liquidity_usd == Decimal("1250.1234567890123456789") for row in liquidity)
                    assert all(row.holder_count == 81 and row.top_holders_pct == Decimal("12.5") for row in holders)
                    assert quotes[0].input_amount == _SIZE and quotes[0].out_amount == 12345
                    assert quotes[0].min_out_amount == 12000 and quotes[0].status == "buildable"
                    assert quotes[2].out_amount is None and quotes[2].status == "unavailable"
                    assert await audit_window(session, {_MINT: _SIZE}, _TAKER, _START, second, _INTERVAL)
                    assert not await audit_window(session, {_MINT: 100}, _TAKER, _START, second, _INTERVAL)
                    assert not await audit_window(session, {_MINT: _SIZE}, _TAKER, second, third, _INTERVAL)
                    assert not await audit_window(session, {_MINT: _SIZE}, _TAKER, third, third + _INTERVAL, _INTERVAL)
                    assert not await audit_window(
                        session, {_MINT: _SIZE}, _TAKER, third + _INTERVAL, third + 2 * _INTERVAL, _INTERVAL,
                    )
                await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(verify())
