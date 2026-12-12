import asyncio
import json
import os
from decimal import Decimal

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from mi.core.config import Settings
from mi.db.connection import database_url
from mi.db.models import (
    Wallet,
    WalletBackfill,
    WalletClusterRun,
    WalletHistoryTransaction,
)
from mi.decode.pump import decode_transaction
from mi.wallets.cluster_report import record_wallet_clusters
from mi.wallets.discovery import record_leaderboard_candidate

_A = "CNf2NzgTKJ6rqvYimgCTFfWN59i23VaL1QKYd5DeHLvo"
_B = "6Z91Dgiz9E44bMW11rQuMBjt1NwwPoQGXFNZieGfVtAb"
_SYSTEM = "11111111111111111111111111111111"
_TRANSFER = "3Bxs4Be78H4q9bW7"  # SystemInstruction::Transfer, 25,000,000 lamports.


def _transaction() -> dict[str, object]:
    return {
        "slot": 100,
        "blockTime": 12,
        "meta": {"err": None, "preBalances": [100_000_000, 0, 1], "innerInstructions": []},
        "transaction": {
            "signatures": ["funding-fixture"],
            "message": {
                "accountKeys": [_A, _B, _SYSTEM],
                "instructions": [{"programIdIndex": 2, "accounts": [0, 1], "data": _TRANSFER}],
            },
        },
    }


def test_failed_or_cpi_transfers_do_not_become_funding_evidence() -> None:
    payload = _transaction()
    decoded = decode_transaction(payload)
    assert len(decoded.standalone_sol_transfers) == 1
    transfer = decoded.standalone_sol_transfers[0]
    assert (transfer.sender, transfer.recipient, transfer.lamports, transfer.recipient_pre_balance) == (
        _A, _B, 25_000_000, 0,
    )
    meta = payload["meta"]
    assert isinstance(meta, dict)
    meta["err"] = "AccountNotFound"
    assert not decode_transaction(payload).standalone_sol_transfers
    meta["err"] = None
    meta["innerInstructions"] = [{"index": 0, "instructions": [
        {"accounts": [0, 1], "data": _TRANSFER, "programIdIndex": 2, "stackHeight": 2},
    ]}]
    assert not decode_transaction(payload).standalone_sol_transfers


def test_cluster_report_records_evidence_once_and_withholds_count_on_conflict() -> None:
    async def verify() -> None:
        settings = Settings.from_env({"DATABASE_URL": os.environ["TEST_DATABASE_URL"]})
        engine = create_async_engine(database_url(settings), hide_parameters=True)
        try:
            async with engine.connect() as connection, connection.begin() as transaction:
                async with AsyncSession(connection) as session:
                    async def evaluate() -> dict[str, object]:
                        return await record_wallet_clusters(
                            session, {_A, _B}, 100, 101, service_addresses=set(), reviewed_funders=set(),
                        )

                    with pytest.raises(ValueError, match="Complete address history required"):
                        await evaluate()
                    for address in (_A, _B):
                        assert await record_leaderboard_candidate(session, address, "https://example.com/leaderboard")
                    wallet_rows = (await session.scalars(select(Wallet).order_by(Wallet.address))).all()
                    for wallet in wallet_rows:
                        session.add(WalletBackfill(
                            wallet_id=wallet.id, start_slot=100, end_slot=101, status="complete",
                            source="fixture", confidence=Decimal(1),
                        ))
                        session.add(WalletHistoryTransaction(
                            wallet_id=wallet.id, signature="funding-fixture", slot=100, failed=False,
                            payload_json=json.dumps(_transaction()), source="fixture", confidence=Decimal(1),
                        ))
                    await session.flush()
                    report = await evaluate()
                    assert await evaluate() == report
                    assert report["confirmations"] == 2
                    assert report["rule_version"] == "v1"
                    links = report["links"]
                    assert isinstance(links, list) and len(links) == 1
                    assert not links[0]["linked"] and len(links[0]["direct_transfers"]) == 1
                    evidence = links[0]["direct_transfers"][0]
                    assert evidence["location"]["signature"] == "funding-fixture"
                    saved = (await session.scalars(select(WalletClusterRun))).one()
                    assert saved.report == report

                    changed = _transaction()
                    changed["blockTime"] = 99
                    await session.execute(update(WalletHistoryTransaction).where(
                        WalletHistoryTransaction.wallet_id == wallet_rows[0].id,
                    ).values(payload_json=json.dumps(changed)))
                    uncertain = await evaluate()
                    assert uncertain["confirmations"] is None and uncertain["links"] == []
                    assert uncertain["issues"] == {
                        "funding-fixture": ["Wallet histories disagree on the finalized transaction"],
                    }
                await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(verify())
