import asyncio
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from mi.backtest.delay import Limits, Quote, QuoteArchive
from mi.backtest.report import copy_delay_report
from mi.core.config import Settings
from mi.db.connection import database_url
from mi.db.models import Pool, Swap, Token, Venue, Wallet, WalletActivity, WalletScore
from mi.db.repositories import insert_once
from mi.decode.pump_layouts import PUMP, WRAPPED_SOL

_A = "CNf2NzgTKJ6rqvYimgCTFfWN59i23VaL1QKYd5DeHLvo"
_B = "6Z91Dgiz9E44bMW11rQuMBjt1NwwPoQGXFNZieGfVtAb"
_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
_START = datetime(2026, 12, 13, tzinfo=UTC)


def test_report_uses_a_preexisting_earlier_cohort_and_holdout_activity() -> None:
    async def verify() -> None:
        def at(seconds: int) -> datetime:
            return _START + timedelta(seconds=seconds)

        limits = Limits(10_000, 1000, 1200, 2400, 2, 2500)
        fixture_archive = QuoteArchive(source="synthetic", taker=_B, quotes=[
            Quote(reference="entry", mint=_MINT, side="buy", observed_at=at(3), input_amount=1000,
                  status="buildable", out_amount=102, min_out_amount=100, fee_lamports=10),
            Quote(reference="check", mint=_MINT, side="sell", observed_at=at(3), input_amount=100,
                  status="buildable", out_amount=1005, min_out_amount=1000, fee_lamports=5),
            Quote(reference="exit", mint=_MINT, side="sell", observed_at=at(22), input_amount=100,
                  status="buildable", out_amount=1120, min_out_amount=1115, fee_lamports=5),
        ])
        archive = QuoteArchive.model_validate_json(fixture_archive.model_dump_json())
        settings = Settings.from_env({"DATABASE_URL": os.environ["TEST_DATABASE_URL"]})
        engine = create_async_engine(database_url(settings), hide_parameters=True)
        try:
            async with engine.connect() as connection, connection.begin() as transaction:
                async with AsyncSession(connection) as session:
                    source = {"source": "fixture", "confidence": Decimal(1)}
                    a = await insert_once(session, Wallet, address=_A, **source)
                    b = await insert_once(session, Wallet, address=_B, **source)
                    mint = await insert_once(session, Token, mint=_MINT, **source)
                    sol = await insert_once(session, Token, mint=WRAPPED_SOL, **source)
                    venue = await insert_once(session, Venue, name="Pump.fun", program_id=PUMP, **source)
                    pool = await insert_once(
                        session, Pool, address="fixture-pool", base_token_id=mint, quote_token_id=sol,
                        venue_id=venue, **source,
                    )
                    for address_id, score, recorded in ((a, 70, -80), (b, 60, -80), (b, 99, 10)):
                        await insert_once(
                            session, WalletScore, wallet_id=address_id, start_slot=1, end_slot=99,
                            as_of=at(-90), observed_at=at(recorded), formula_version="v1",
                            report={"cohort": sorted([_A, _B])}, result_digest=f"{address_id}-{recorded}",
                            score=Decimal(score), **source,
                        )
                    for address_id, address, slot, side, timestamp in (
                        (a, _A, 100, "buy", 1), (a, _A, 101, "sell", 20), (b, _B, 100, "buy", 1),
                    ):
                        swap = await insert_once(
                            session, Swap, signature=f"{address}-{slot}", instruction_index=0,
                            slot=slot, block_time=at(timestamp), wallet_address=address, pool_id=pool,
                            side=side, base_amount=100, quote_amount=1000, **source,
                        )
                        await insert_once(
                            session, WalletActivity, swap_id=swap, wallet_id=address_id,
                            token_amount=100, kind="buy" if side == "buy" else "exit_observed_accounts",
                            observed_at=at(timestamp + 1), **source,
                        )

                    report = await copy_delay_report(
                        session, archive, "fixture-digest", limits, score_time=at(-90), training_end_slot=99,
                        start_slot=100, end_slot=101, start=_START, end=at(200), approval_seconds=30, top=1,
                    )
                    assert "# Copy-delay experiment" in report and "Synthetic quote fixture" in report
                    assert f"| 1 | `{_A}` | 1 | 1 |" in report and f"| 1 | `{_B}`" not in report
                    assert "| Fixed (2s) | 1 | 1 | 1 | 1 | 0 | 0 | 15 | 100 | 0 | 100 | 0 |" in report
                    assert all(label in report for label in ("Fixed (10s)", "Fixed (60s)", "Human approval (30s)"))
                    with pytest.raises(ValueError, match="before the holdout"):
                        await copy_delay_report(
                            session, archive, "fixture-digest", limits, score_time=at(-90), training_end_slot=100,
                            start_slot=100, end_slot=101, start=_START, end=at(200), approval_seconds=30, top=1,
                        )
                await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(verify())
