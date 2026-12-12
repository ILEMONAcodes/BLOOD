import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from mi.core.config import Settings
from mi.db.connection import database_url
from mi.db.models import (
    QuoteSnapshot,
    Token,
    Wallet,
    WalletBackfill,
    WalletHistoryTransaction,
    WalletScore,
)
from mi.db.repositories import insert_once
from mi.wallets.report import reconstruct_wallet
from mi.wallets.scoring import record_wallet_scores

_FIXTURES = Path(__file__).parents[1] / "fixtures" / "pump"


def test_positions_report_requires_complete_history_and_a_matching_fresh_quote() -> None:
    async def verify() -> None:
        first = json.loads((_FIXTURES / "explorer-audit.json").read_text())[0]
        trade = first["observations"][0]
        signature, address, mint = first["signature"], trade["wallet"], trade["mint"]
        raw = (_FIXTURES / f"{signature}.json").read_text()
        slot = trade["location"]["slot"]
        as_of = datetime.fromtimestamp(trade["location"]["block_time"], UTC)
        amount = trade["wallet_base_transfer"]
        settings = Settings.from_env({"DATABASE_URL": os.environ["TEST_DATABASE_URL"]})
        engine = create_async_engine(database_url(settings), hide_parameters=True)
        try:
            async with engine.connect() as connection, connection.begin() as transaction:
                async with AsyncSession(connection) as session:
                    evidence = {"source": "fixture", "confidence": Decimal(1)}
                    wallet_id = await insert_once(session, Wallet, address=address, **evidence)
                    token_id = await insert_once(session, Token, mint=mint, **evidence)
                    assert wallet_id is not None and token_id is not None
                    with pytest.raises(ValueError, match="complete address-history"):
                        await reconstruct_wallet(session, address, slot, slot)

                    await insert_once(
                        session, WalletBackfill, wallet_id=wallet_id, start_slot=slot, end_slot=slot,
                        status="complete", reached_lower_bound=True, **evidence,
                    )
                    await insert_once(
                        session, WalletHistoryTransaction, wallet_id=wallet_id, signature=signature,
                        slot=slot, failed=False, payload_json=raw, **evidence,
                    )
                    common = {
                        **evidence, "token_id": token_id, "taker": address,
                        "input_amount": amount, "out_amount": 8_200_000_000, "min_out_amount": 8_000_000_000,
                    }
                    for offset, status in [(10, "buildable"), (1, "route_only"), (-1, "buildable")]:
                        mark_time = as_of - timedelta(seconds=offset)
                        await insert_once(
                            session, QuoteSnapshot, **common, observed_at=mark_time, scheduled_at=mark_time,
                            status=status,
                        )
                    report = await reconstruct_wallet(session, address, slot, slot)
                    positions = report["positions"]
                    assert isinstance(positions, dict)
                    position = positions[mint]
                    assert position["open_known_cost_lamports"] == 7_379_325_687
                    assert position["unrealized_pnl_lamports"] is None
                    mark_time = as_of - timedelta(seconds=2)
                    mark = await insert_once(
                        session, QuoteSnapshot, **common, observed_at=mark_time, scheduled_at=mark_time,
                        status="buildable",
                    )
                    report = await reconstruct_wallet(session, address, slot, slot)
                    positions = report["positions"]
                    assert isinstance(positions, dict)
                    assert positions[mint]["unrealized_pnl_lamports"] == 620_674_313
                    assert positions[mint]["valuation_quote_id"] == str(mark)

                    scores = await record_wallet_scores(session, [address], slot, slot, as_of)
                    assert scores["formula_version"] == "v1"
                    assert await record_wallet_scores(session, [address, address], slot, slot, as_of) == scores
                    score = (await session.scalars(select(WalletScore))).one()
                    assert score.wallet_id == wallet_id and score.score is None
                    assert score.formula_version == "v1" and score.as_of == as_of
                    reasons = score.report["reasons"]
                    assert isinstance(reasons, list) and "Fewer than 50 priced closed trades" in reasons

                    await insert_once(
                        session, WalletHistoryTransaction, wallet_id=wallet_id, signature="second",
                        slot=slot, failed=False, payload_json=raw, **evidence,
                    )
                    with pytest.raises(ValueError, match="Block transaction order"):
                        await reconstruct_wallet(session, address, slot, slot)
                await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(verify())
