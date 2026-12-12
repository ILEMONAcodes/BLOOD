import asyncio
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from redis.asyncio import Redis
from websockets.asyncio.server import ServerConnection, serve

from mi.core.config import Settings
from mi.ingest.runner import HistoryGap, reconcile, run_address
from mi.ingest.store import Cursor, IngestBacklogFull, RedisIngestStore
from mi.providers import helius_stream
from mi.providers.helius import HeliusClient
from mi.providers.helius_stream import HeliusLogs, SignatureEvent

_ADDRESS = "11111111111111111111111111111111"
_SETTINGS = Settings.from_env({"HELIUS_API_KEY": "dummy-fixture-key"})


@asynccontextmanager
async def _redis_store(
    *signatures: str, capacity: int = 10_000
) -> AsyncIterator[tuple[Redis, RedisIngestStore, str]]:
    namespace = f"mi:{{ingest-test-{uuid4().hex}}}"
    async with Redis.from_url(
        os.environ["TEST_REDIS_URL"], decode_responses=True
    ) as redis:
        store = RedisIngestStore(redis, capacity, namespace=namespace)
        try:
            yield redis, store, namespace
        finally:
            await redis.delete(
                store.stream_key,
                f"{namespace}:cursor:{_ADDRESS}",
                *(f"{namespace}:seen:{signature}" for signature in signatures),
            )


def _row(signature: str, slot: int, *, failed: bool = False) -> dict[str, object]:
    return {
        "signature": signature,
        "slot": slot,
        "err": {"InstructionError": [0, "Custom"]} if failed else None,
    }


def _page(
    history: list[dict[str, object]], options: dict[str, Any]
) -> list[dict[str, object]]:
    before = options.get("before")
    start = 0
    if before is not None:
        start = next(
            index + 1 for index, row in enumerate(history) if row["signature"] == before
        )
    limit: int = options["limit"]
    return history[start : start + limit]


async def _wait_for_signatures(
    redis: Redis, key: str, expected: set[str]
) -> list[dict[str, str]]:
    async with asyncio.timeout(10):
        while True:
            entries: list[tuple[str, dict[str, str]]] = await redis.xrange(
                key, count=20
            )
            rows = [entry for _, entry in entries]
            if expected <= {entry["signature"] for entry in rows}:
                return rows
            await asyncio.sleep(0.01)


def test_disconnect_backfills_and_deduplicates_after_a_process_restart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture_path = Path(__file__).parents[1] / "fixtures" / "helius_logs.json"
    fixtures = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert _SETTINGS.helius_api_key is not None
    logs = HeliusLogs(_SETTINGS.helius_api_key)
    history_rows: list[dict[str, object]] = []
    methods: list[str] = []
    connections = 0
    first_live_seen = asyncio.Event()

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        methods.append(payload["method"])
        if payload["method"] == "getSlot":
            result: object = 100
        else:
            assert payload["method"] == "getSignaturesForAddress"
            assert connections > 0  # Resubscribe before fetching history.
            result = _page(history_rows, payload["params"][1])
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": payload["id"], "result": result}
        )

    async def notify(socket: ServerConnection, signature: str, slot: int) -> None:
        message = json.loads(json.dumps(fixtures["notification"]))
        message["params"]["result"]["context"]["slot"] = slot
        message["params"]["result"]["value"]["signature"] = signature
        await socket.send(json.dumps(message))

    async def socket_handler(socket: ServerConnection) -> None:
        nonlocal connections
        connections += 1
        current = connections
        assert (
            socket.request is not None
            and socket.request.path == "/?api-key=dummy-fixture-key"
        )
        assert json.loads(await socket.recv()) == {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "logsSubscribe",
            "params": [{"mentions": [_ADDRESS]}, {"commitment": "finalized"}],
        }
        await socket.send(json.dumps(fixtures["accepted"]))
        if current == 1:
            await socket.send(json.dumps(fixtures["notification"]))
            await first_live_seen.wait()
            await socket.close(code=1011)
            history_rows[:] = [
                _row("gap-last", 103),
                _row("gap-second", 102, failed=True),
                _row("gap-first", 102),
                _row("live-first", 101),
            ]
        elif current == 2:
            await notify(socket, "gap-first", 102)
            await notify(socket, "live-second", 104)
            await socket.wait_closed()
        else:
            await notify(socket, "live-second", 104)
            await notify(socket, "live-third", 106)
            await socket.wait_closed()

    async def verify() -> None:
        expected = {"live-first", "gap-first", "gap-second", "gap-last", "live-second"}
        all_signatures = expected | {"during-restart", "live-third"}
        async with (
            _redis_store(*all_signatures) as (redis, store, namespace),
            serve(socket_handler, "127.0.0.1", 0) as server,
            httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http,
        ):
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setattr(helius_stream, "_WS_URL", f"ws://127.0.0.1:{port}/")
            history = HeliusClient(http, _SETTINGS)
            task = asyncio.create_task(run_address(_ADDRESS, history, logs, store))
            try:
                await _wait_for_signatures(redis, store.stream_key, {"live-first"})
                assert await store.cursor(_ADDRESS) == Cursor(100)
                first_live_seen.set()
                rows = await _wait_for_signatures(redis, store.stream_key, expected)
                assert len(rows) == len(expected)
                assert (
                    next(row for row in rows if row["signature"] == "gap-second")[
                        "failed"
                    ]
                    == "1"
                )
                assert await store.cursor(_ADDRESS) == Cursor(103, "gap-last")
            finally:
                first_live_seen.set()
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

            history_rows[:0] = [_row("during-restart", 105), _row("live-second", 104)]
            async with Redis.from_url(
                os.environ["TEST_REDIS_URL"], decode_responses=True
            ) as new_redis:
                restarted_store = RedisIngestStore(
                    new_redis, 10_000, namespace=namespace
                )
                task = asyncio.create_task(
                    run_address(_ADDRESS, history, logs, restarted_store)
                )
                try:
                    rows = await _wait_for_signatures(
                        new_redis, restarted_store.stream_key, all_signatures
                    )
                    assert len(rows) == len(all_signatures)
                    assert await restarted_store.cursor(_ADDRESS) == Cursor(
                        105, "during-restart"
                    )
                    assert connections == 3 and methods.count("getSlot") == 1
                finally:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task

    asyncio.run(verify())


def test_backfill_pages_through_the_anchor_slot_and_rejects_missing_history() -> None:
    history_rows = [
        _row("head", 101),
        _row("same-slot-first", 100),
        _row("anchor", 100),
        _row("same-slot-last", 100),
        _row("before-start", 99),
    ]
    before_values: list[object] = []

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        options = payload["params"][1]
        before_values.append(options.get("before"))
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": payload["id"],
                "result": _page(history_rows, options),
            },
        )

    async def verify() -> None:
        signatures = {"head", "same-slot-first", "anchor", "same-slot-last"}
        async with (
            _redis_store(*signatures, "new-head", "before-start") as (redis, store, _),
            httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http,
        ):
            await store.publish(SignatureEvent("anchor", 100, False))
            await store.initialize(_ADDRESS, Cursor(100, "anchor"))
            history = HeliusClient(http, _SETTINGS)
            await reconcile(_ADDRESS, history, store, page_size=2)
            rows = await _wait_for_signatures(redis, store.stream_key, signatures)
            assert len(rows) == len(signatures)
            assert before_values == [None, "same-slot-first", "same-slot-last"]
            assert await store.cursor(_ADDRESS) == Cursor(101, "head")

            history_rows[0] = _row("new-head", 102)
            with pytest.raises(HistoryGap, match="missing"):
                await reconcile(_ADDRESS, history, store, page_size=2)
            assert await store.cursor(_ADDRESS) == Cursor(101, "head")

    asyncio.run(verify())


def test_redis_admission_is_idempotent_and_stops_without_trimming_pending_signatures() -> (
    None
):
    async def verify() -> None:
        async with _redis_store("one", "two", capacity=1) as (redis, store, namespace):
            event = SignatureEvent("one", 100, False)
            await asyncio.gather(*(store.publish(event) for _ in range(8)))
            await store.publish(event)
            with pytest.raises(IngestBacklogFull):
                await store.publish(SignatureEvent("two", 101, False))
            assert await redis.xlen(store.stream_key) == 1
            assert await redis.get(f"{namespace}:seen:two") is None

    asyncio.run(verify())
