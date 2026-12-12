import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mi.db.models import HolderSnapshot, LiquiditySnapshot, QuoteSnapshot, Token
from mi.db.repositories import insert_once
from mi.providers.jupiter import JupiterError, JupiterMarket, SellQuote, TokenMetrics

_LOG = logging.getLogger(__name__)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def utc_now() -> datetime:
    return datetime.now(UTC)


def tick_at(stamp: datetime, interval: timedelta) -> datetime:
    return _EPOCH + ((stamp - _EPOCH) // interval) * interval


async def record_tick(
    sessions: async_sessionmaker[AsyncSession],
    market: JupiterMarket,
    mint: str,
    amount: int,
    taker: str | None,
    tick: datetime,
    *,
    clock: Callable[[], datetime] = utc_now,
) -> None:
    async with sessions() as session:
        existing = await session.scalar(
            select(QuoteSnapshot.id).join(Token, Token.id == QuoteSnapshot.token_id)
            .where(Token.mint == mint, QuoteSnapshot.scheduled_at == tick)
        )
    if existing is not None:
        return

    try:
        metrics = await market.token_metrics(mint)
    except JupiterError as error:
        _LOG.warning("Token metrics for %s unavailable. %s", mint, error)
        metrics = TokenMetrics()
    metrics_at = clock()
    try:
        quote = await market.sell_quote(mint, amount, taker)
    except JupiterError as error:
        _LOG.warning("Sell quote for %s unavailable. %s", mint, error)
        quote = SellQuote("unavailable")
    quoted_at = clock()

    async with sessions.begin() as session:
        token_id = await insert_once(
            session, Token, mint=mint, source="recorder configuration", confidence=Decimal(0),
        )
        if token_id is None:
            token_id = (await session.execute(select(Token.id).where(Token.mint == mint))).scalar_one()
        common = {"token_id": token_id, "scheduled_at": tick}
        # Claim the tick first so concurrent attempts cannot mix observations.
        quote_id = await insert_once(
            session, QuoteSnapshot, **common,
            source="Jupiter Swap V2 order", observed_at=quoted_at,
            confidence=Decimal(quote.status != "unavailable"),
            input_amount=amount, taker=taker, status=quote.status, out_amount=quote.out_amount,
            min_out_amount=quote.min_out_amount, slippage_bps=quote.slippage_bps,
            price_impact_pct=quote.price_impact_pct,
        )
        if quote_id is None:
            return
        data = common | {
            "source": "Jupiter Tokens V2 search",
            "provider_updated_at": metrics.updated_at,
            "observed_at": metrics_at,
        }
        await insert_once(
            session, LiquiditySnapshot, **data,
            confidence=Decimal("0.5") if metrics.liquidity_usd is not None else Decimal(0),
            liquidity_usd=metrics.liquidity_usd,
        )
        await insert_once(
            session, HolderSnapshot, **data,
            confidence=Decimal("0.5") if metrics.top_holders_pct is not None else Decimal(0),
            holder_count=metrics.holder_count, top_holders_pct=metrics.top_holders_pct,
        )


async def run_recorder(
    sessions: async_sessionmaker[AsyncSession],
    market: JupiterMarket,
    targets: dict[str, int],
    taker: str | None,
    interval: timedelta,
) -> None:
    while True:
        tick = tick_at(utc_now(), interval)
        deadline = tick + interval
        for mint, amount in targets.items():
            if utc_now() >= deadline:
                _LOG.warning("Snapshot interval ended before all tokens could be sampled")
                break
            await record_tick(sessions, market, mint, amount, taker, tick)
        await asyncio.sleep(max(0, (deadline - utc_now()).total_seconds()))


async def audit_window(
    session: AsyncSession,
    targets: dict[str, int],
    taker: str | None,
    start: datetime,
    end: datetime,
    interval: timedelta,
) -> bool:
    """Return true only when every expected tick has timely, complete observations."""
    expected = (end - start) // interval
    complete = True
    for mint, amount in targets.items():
        quote = QuoteSnapshot
        liquidity = LiquiditySnapshot
        holder = HolderSnapshot
        statement = (
            select(quote.scheduled_at)
            .join(Token, Token.id == quote.token_id)
            .join(liquidity, (liquidity.token_id == quote.token_id) & (liquidity.scheduled_at == quote.scheduled_at))
            .join(holder, (holder.token_id == quote.token_id) & (holder.scheduled_at == quote.scheduled_at))
            .where(
                Token.mint == mint,
                quote.input_amount == amount,
                quote.taker == taker,
                quote.status == ("route_only" if taker is None else "buildable"),
                quote.min_out_amount > 0,
                quote.out_amount >= quote.min_out_amount,
                quote.slippage_bps.is_not(None),
                quote.price_impact_pct.is_not(None),
                quote.scheduled_at >= start,
                quote.scheduled_at < end,
                liquidity.liquidity_usd.is_not(None),
                holder.holder_count.is_not(None),
                holder.top_holders_pct.is_not(None),
                *(
                    condition
                    for snapshot in (quote, liquidity, holder)
                    for condition in (
                        snapshot.observed_at >= snapshot.scheduled_at,
                        snapshot.observed_at < snapshot.scheduled_at + interval,
                    )
                ),
                *(
                    condition
                    for metrics in (liquidity, holder)
                    for condition in (
                        metrics.provider_updated_at >= metrics.observed_at - interval,
                        metrics.provider_updated_at <= metrics.observed_at,
                    )
                ),
            )
        )
        captured = set(await session.scalars(statement))
        gaps = [tick for i in range(expected) if (tick := start + i * interval) not in captured]
        if gaps:
            _LOG.error("%s has %d/%d complete ticks. First gap at %s", mint, expected - len(gaps), expected, gaps[0])
            complete = False
        else:
            _LOG.info("%s has %d/%d complete ticks", mint, expected, expected)
    return complete
