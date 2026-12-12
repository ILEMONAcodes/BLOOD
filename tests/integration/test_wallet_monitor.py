import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mi.bot.runner import handle_update
from mi.core.config import Settings
from mi.db.connection import database_url
from mi.db.models import (
    Swap,
    WalletActivity,
    WalletFeedObservation,
    WalletHistoryTransaction,
    WalletScore,
)
from mi.db.repositories import insert_once
from mi.decode.pump import decode_transaction
from mi.ingest.consumer import SignatureConsumer
from mi.ingest.store import RedisIngestStore
from mi.providers.helius import HeliusClient
from mi.providers.helius_stream import SignatureEvent
from mi.providers.telegram import BotIdentity, Update
from mi.wallets.accounting import inspect_wallet_activity
from mi.worker.wallets import archive_entry, consume_batch, register_monitored_wallets

_FIXTURES = Path(__file__).parents[1] / "fixtures" / "pump"
_AUDIT = json.loads((_FIXTURES / "explorer-audit.json").read_text())
_WALLET = _AUDIT[0]["observations"][0]["wallet"]
_SECOND = _AUDIT[1]["observations"][0]["wallet"]
_THIRD = _AUDIT[2]["observations"][0]["wallet"]


@pytest.mark.parametrize(
    ("signature_prefix", "kind"),
    [("1kRvXEL", "add"), ("8h4AGzG", "partial_exit"), ("24pDSk7", "exit_observed_accounts")],
)
def test_monitor_classifies_observed_account_activity(signature_prefix: str, kind: str) -> None:
    entry = next(row for row in _AUDIT if row["signature"].startswith(signature_prefix))
    payload = json.loads((_FIXTURES / f"{entry['signature']}.json").read_text())
    swap, = decode_transaction(payload).swaps
    events, issues = inspect_wallet_activity(payload, swap.wallet, [swap])
    assert not issues and len(events) == 1 and events[0].kind == kind
    assert events[0].quote_lamports is not None


def test_monitor_reclaims_pending_entries_and_telegram_shows_only_latest_comparable_scores() -> None:
    async def verify() -> None:
        settings = Settings.from_env({
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "HELIUS_API_KEY": "fixture-key",
            "WALLET_MONITOR_ADDRESSES": f"{_WALLET},{_SECOND},{_THIRD}",
            "TELEGRAM_ALLOWED_USER_IDS": "123",
        })
        engine = create_async_engine(database_url(settings), hide_parameters=True)
        namespace = f"mi:{{monitor-test-{uuid4().hex}}}"
        first = _AUDIT[0]
        signature = first["signature"]
        failed_signature = _AUDIT[1]["signature"]
        payload = json.loads((_FIXTURES / f"{signature}.json").read_text())
        slot = payload["slot"]
        failed_payload = json.loads(json.dumps(payload))
        failed_payload["transaction"]["signatures"][0] = failed_signature
        failed_payload["meta"]["err"] = {"InstructionError": [0, "fixture failure"]}
        unavailable = True
        calls: list[str] = []

        def fixture(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            requested, options = body["params"]
            assert body["method"] == "getTransaction" and options["commitment"] == "finalized"
            calls.append(requested)
            result = None if unavailable else payload if requested == signature else failed_payload
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

        def command(number: int, text: str, sender: int = 123) -> Update:
            return Update(number, {
                "from": {"id": sender, "is_bot": False},
                "chat": {"id": sender, "type": "private"}, "text": text,
            })

        try:
            async with (
                engine.connect() as connection,
                connection.begin() as transaction,
                Redis.from_url(os.environ["TEST_REDIS_URL"], decode_responses=True) as redis,
                httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as http,
            ):
                sessions = async_sessionmaker(connection, join_transaction_mode="create_savepoint")
                async with sessions.begin() as session:
                    wallets = await register_monitored_wallets(session, settings.wallet_monitor_addresses)
                store = RedisIngestStore(redis, 10, namespace=namespace)
                try:
                    helius = HeliusClient(http, settings)
                    first_worker = SignatureConsumer(redis, store.stream_key, claim_idle_ms=0)
                    await first_worker.initialize()
                    await store.publish(SignatureEvent(signature, slot, False))
                    await consume_batch(first_worker, sessions, helius, wallets, block_ms=5)
                    assert await redis.xlen(store.stream_key) == 1

                    unavailable = False
                    restarted = SignatureConsumer(redis, store.stream_key, claim_idle_ms=0)
                    await restarted.initialize()
                    entry, = await restarted.read(block_ms=5)
                    await archive_entry(sessions, helius, wallets, store.stream_key, entry)
                    # Simulate exit after database commit and before the Redis acknowledgment.
                    assert await redis.xlen(store.stream_key) == 1

                    recovered = SignatureConsumer(redis, store.stream_key, claim_idle_ms=0)
                    await recovered.initialize()
                    await consume_batch(recovered, sessions, helius, wallets, block_ms=5)
                    assert await redis.xlen(store.stream_key) == 0
                    assert calls == [signature, signature]

                    await store.publish(SignatureEvent(failed_signature, slot, True))
                    await redis.xadd(store.stream_key, {"signature": "malformed"})
                    await consume_batch(recovered, sessions, helius, wallets, block_ms=5)
                    assert await redis.xlen(store.stream_key) == 0
                    assert calls == [signature, signature, failed_signature]
                    async with sessions.begin() as session:
                        entries = (await session.scalars(select(WalletFeedObservation))).all()
                        assert sorted(row.status for row in entries) == ["processed", "processed", "rejected"]
                        histories = (await session.scalars(select(WalletHistoryTransaction))).all()
                        assert {row.signature: row.failed for row in histories} == {signature: False, failed_signature: True}
                        activity = (await session.scalars(select(WalletActivity))).one()
                        swap = await session.get(Swap, activity.swap_id)
                        assert swap is not None and swap.signature == signature and swap.side == "buy"
                        assert activity.kind == "buy" and activity.quote_lamports == 7_379_026_386

                        moment = datetime(2026, 12, 10, tzinfo=UTC)
                        cohort = sorted(wallets)
                        # Use explicit observation dates to establish the newest revision.
                        scores = [
                            (_THIRD, Decimal(99), [_THIRD], moment - timedelta(days=1), moment),
                            (_SECOND, Decimal(60), cohort, moment, moment),
                            (_WALLET, Decimal(70), cohort, moment, moment),
                            (_WALLET, None, cohort, moment, moment + timedelta(seconds=1)),
                        ]
                        for index, (address, score, members, as_of, observed_at) in enumerate(scores):
                            await insert_once(
                                session, WalletScore, wallet_id=wallets[address], score=score,
                                start_slot=slot, end_slot=slot, as_of=as_of, observed_at=observed_at,
                                source="fixture", confidence=Decimal(1), formula_version="v1",
                                result_digest=str(index), report={"cohort": members},
                            )
                    identity = BotIdentity(123456, "test_mi_bot")
                    assert await handle_update(sessions, settings, identity, command(1, "/wallets", sender=234)) is None
                    listing = await handle_update(sessions, settings, identity, command(2, "/wallets"))
                    assert listing is not None and listing[1].startswith("PAPER\n")
                    assert _WALLET in listing[1] and f"Slot {slot}" in listing[1]
                    assert _THIRD in listing[1] and "No activity recorded" in listing[1]
                    ranking = await handle_update(sessions, settings, identity, command(3, "/topwallets"))
                    assert ranking is not None and "Wallet research scores" in ranking[1]
                    assert _SECOND in ranking[1] and "60.00" in ranking[1]
                    assert _THIRD not in ranking[1] and _WALLET not in ranking[1]
                    assert await handle_update(sessions, settings, identity, command(3, "/topwallets")) is None
                finally:
                    await redis.delete(
                        store.stream_key, f"{namespace}:seen:{signature}", f"{namespace}:seen:{failed_signature}",
                    )
                await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(verify())
