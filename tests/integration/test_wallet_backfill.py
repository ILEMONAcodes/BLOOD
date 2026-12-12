import asyncio
import json
import os
from dataclasses import replace
from decimal import Decimal

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mi.core.config import Settings
from mi.db.connection import database_url
from mi.db.models import (
    Wallet,
    WalletBackfill,
    WalletCandidateSource,
    WalletHistoryTransaction,
)
from mi.providers.helius import HeliusClient
from mi.wallets.backfill import BackfillResult, backfill_wallet
from mi.wallets.discovery import record_leaderboard_candidate

_WALLET = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
_FAILURE = {"InstructionError": [2, "fixture failure"]}


def test_backfill_checkpoints_pages_enforces_budget_and_recovers_missing_transactions() -> None:
    async def verify() -> None:
        settings = Settings.from_env({
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "HELIUS_API_KEY": "fixture-key",
            "HELIUS_RPC_REQUESTS_PER_SECOND": "100",
        })
        url = database_url(settings)
        engine = create_async_engine(url, hide_parameters=True)
        sessions = async_sessionmaker(engine)
        calls: list[tuple[str, object]] = []
        missing = True
        throttle = False

        def fixture(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            method = body["method"]
            value, options = body["params"]
            assert options["commitment"] == "finalized"
            result: object
            if method == "getSignaturesForAddress":
                assert value == _WALLET and options["minContextSlot"] == 120
                before = options.get("before")
                calls.append((method, before))
                if before is None:
                    result = [
                        {"slot": 130, "signature": "too-new", "err": None},
                        {"slot": 120, "signature": "first", "err": None, "transactionIndex": 7},
                        {"slot": 110, "signature": "failed", "err": _FAILURE, "transactionIndex": 5},
                    ]
                else:
                    assert before == "failed"
                    result = [
                        {"slot": 110, "signature": "same-slot", "err": None, "transactionIndex": 2},
                        {"slot": 99, "signature": "lower-boundary", "err": None},
                    ]
            else:
                assert method == "getTransaction" and options["encoding"] == "json"
                calls.append((method, value))
                assert value in ("first", "failed", "same-slot")
                if value == "first" and throttle:
                    return httpx.Response(503)
                if value == "failed" and missing:
                    return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": None})
                account_keys = [_WALLET]
                meta: dict[str, object] = {
                    "err": _FAILURE if value == "failed" else None, "fee": 5000,
                    "postBalances": [9007199254740993], "uiAmount": "EXACT_UI_NUMBER",
                }
                if value == "same-slot":
                    account_keys = []
                    meta["loadedAddresses"] = {"writable": [_WALLET], "readonly": []}
                result = {
                    "slot": 120 if value == "first" else 110,
                    "transaction": {"signatures": [value], "message": {"accountKeys": account_keys}},
                    "meta": meta,
                }
            raw = json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": result})
            return httpx.Response(200, text=raw.replace('"EXACT_UI_NUMBER"', "0.1234567890123456789"))

        async def no_sleep(seconds: float) -> None:
            assert seconds > 0

        async def run(credits: int) -> BackfillResult:
            worker_engine = create_async_engine(url, hide_parameters=True)
            try:
                async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as http:
                    return await backfill_wallet(
                        async_sessionmaker(worker_engine),
                        HeliusClient(http, replace(settings, helius_rpc_credit_budget=credits), sleep=no_sleep),
                        address=_WALLET, start_slot=100, end_slot=120,
                    )
            finally:
                await worker_engine.dispose()

        async with sessions.begin() as session:
            assert await record_leaderboard_candidate(session, _WALLET, "https://example.com/leaderboard")
            wallet_id = (await session.execute(select(Wallet.id).where(Wallet.address == _WALLET))).scalar_one()
        try:
            partial = BackfillResult("partial", "RPC credit budget exhausted", 1)
            assert await run(1) == partial  # Save the page before attempting any transaction.
            throttle = True
            assert await run(1) == partial  # A failed dispatch consumes the budget before its retry.
            throttle = False

            gap = await run(2)
            assert gap == BackfillResult("uncertain", "Finalized transaction payload unavailable", 2)
            async with sessions() as session:
                checkpoint = (await session.scalars(select(WalletBackfill))).one()
                assert checkpoint.before_signature == "failed"
                assert [entry["signature"] for entry in checkpoint.pending] == ["failed"]
                stored = (await session.scalars(select(WalletHistoryTransaction))).one()
                payload = json.loads(stored.payload_json, parse_float=Decimal)
                assert stored.signature == "first"
                assert payload["meta"]["uiAmount"] == Decimal("0.1234567890123456789")
                assert payload["meta"]["postBalances"] == [9007199254740993]

            missing = False
            assert await run(1) == partial  # Only retry the unresolved transaction.
            assert await run(1) == partial  # Save the next page with part of the same slot.
            assert await run(1) == BackfillResult("complete", None, 1)
            assert await run(1) == BackfillResult("complete", None, 0)
            assert calls == [
                ("getSignaturesForAddress", None),
                ("getTransaction", "first"),
                ("getTransaction", "first"),
                ("getTransaction", "failed"),
                ("getTransaction", "failed"),
                ("getSignaturesForAddress", "failed"),
                ("getTransaction", "same-slot"),
            ]

            async with sessions() as session:
                stored_rows = {
                    row.signature: row for row in await session.scalars(select(WalletHistoryTransaction))
                }
                assert set(stored_rows) == {"first", "failed", "same-slot"}
                assert stored_rows["failed"].failed and stored_rows["failed"].transaction_index == 5
                assert json.loads(stored_rows["failed"].payload_json)["meta"]["fee"] == 5000
                assert stored_rows["same-slot"].transaction_index == 2
        finally:
            try:
                async with sessions.begin() as session:
                    await session.execute(delete(WalletBackfill).where(WalletBackfill.wallet_id == wallet_id))
                    await session.execute(delete(WalletHistoryTransaction).where(
                        WalletHistoryTransaction.wallet_id == wallet_id,
                    ))
                    await session.execute(delete(WalletCandidateSource).where(WalletCandidateSource.wallet_id == wallet_id))
                    await session.execute(delete(Wallet).where(Wallet.id == wallet_id))
            finally:
                await engine.dispose()

    asyncio.run(verify())
