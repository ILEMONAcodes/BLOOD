import asyncio
import json
import os
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mi.core.config import Settings
from mi.db.connection import database_url
from mi.db.models import Pool, Swap, Token, Wallet, WalletCandidateSource
from mi.providers.helius import HeliusClient
from mi.wallets.discovery import discover_in_pool, record_leaderboard_candidate

_FIXTURES = Path(__file__).parents[1] / "fixtures" / "pump"


def test_wallet_discovery_preserves_provenance_and_ignores_unrelated_activity() -> None:
    async def verify() -> None:
        cases = json.loads((_FIXTURES / "explorer-audit.json").read_text())
        tracked, unrelated = cases[:2]
        observed = tracked["observations"][0]
        watched: dict[str, dict[str, Any]] = {
            case["signature"]: json.loads((_FIXTURES / f"{case['signature']}.json").read_text())
            for case in (tracked, unrelated)
        }
        unavailable = "unavailable-signature-fixture"
        failed = "failed-signature-fixture"
        settings = Settings.from_env({
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"],
            "HELIUS_API_KEY": "test-key",
            "HELIUS_RPC_REQUESTS_PER_SECOND": "100",
        })
        requested: list[str] = []
        mismatch = False

        def rpc_fixture(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            params = body["params"]
            assert params[1]["commitment"] == "finalized"
            if body["method"] == "getSignaturesForAddress":
                assert params[0] == observed["pool"] and params[1]["limit"] == 4
                rows: list[dict[str, object]] = [
                    {"signature": signature, "slot": raw["slot"], "err": None}
                    for signature, raw in watched.items()
                ]
                rows.extend([
                    {"signature": unavailable, "slot": 10, "err": None},
                    {"signature": failed, "slot": 9, "err": {"InstructionError": [0, "fixture"]}},
                ])
                result: object = rows
            else:
                assert body["method"] == "getTransaction" and params[1]["encoding"] == "json"
                signature = params[0]
                requested.append(signature)
                raw = watched.get(signature)
                result = {**raw, "slot": raw["slot"] + 1} if mismatch and raw is not None else raw
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

        engine = create_async_engine(database_url(settings), hide_parameters=True)
        try:
            async with engine.connect() as connection, connection.begin() as transaction:
                sessions = async_sessionmaker(connection, join_transaction_mode="create_savepoint")
                async with httpx.AsyncClient(transport=httpx.MockTransport(rpc_fixture)) as http:
                    cli = HeliusClient(http, settings)
                    reference = "https://example.com/wallet-leaderboard"
                    async with sessions.begin() as session:
                        assert await record_leaderboard_candidate(session, observed["wallet"], reference)
                        assert not await record_leaderboard_candidate(session, observed["wallet"], reference)

                    mint_address: str = observed["mint"]
                    pool_address: str = observed["pool"]
                    assert await discover_in_pool(sessions, cli, mint=mint_address, pool=pool_address, limit=4) == (1, 1)
                    assert await discover_in_pool(sessions, cli, mint=mint_address, pool=pool_address, limit=4) == (0, 1)
                    assert requested == [*watched, unavailable] * 2

                    mismatch = True
                    with pytest.raises(ValueError, match="signature and slot"):
                        await discover_in_pool(sessions, cli, mint=mint_address, pool=pool_address, limit=4)

                async with sessions() as session:
                    wallet = (await session.scalars(select(Wallet))).one()
                    assert wallet.address == observed["wallet"]
                    sources = {row.source: row for row in (await session.scalars(
                        select(WalletCandidateSource).where(WalletCandidateSource.wallet_id == wallet.id)
                    ))}
                    assert set(sources) == {"public_leaderboard", "helius_finalized_swap"}
                    leaderboard = sources["public_leaderboard"]
                    assert leaderboard.reference == reference and leaderboard.swap_id is None
                    assert leaderboard.confidence == Decimal(0)
                    evidence = sources["helius_finalized_swap"]
                    assert evidence.reference is None and evidence.confidence == Decimal(1)

                    swap = (await session.scalars(select(Swap))).one()
                    assert evidence.swap_id == swap.id
                    assert swap.wallet_address == observed["wallet"] and swap.signature == tracked["signature"]
                    assert swap.instruction_index == observed["location"]["instruction_index"]
                    assert swap.slot == observed["location"]["slot"]
                    assert swap.base_amount == observed["base_amount"]
                    pool = (await session.scalars(select(Pool).where(Pool.id == swap.pool_id))).one()
                    mint = (await session.scalars(select(Token).where(Token.id == pool.base_token_id))).one()
                    assert mint.mint == observed["mint"] and pool.address == observed["pool"]
                await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(verify())
