import asyncio
import logging
import random

from mi.ingest.store import Cursor, RedisIngestStore
from mi.providers.helius import HeliusClient, HeliusCreditLimitError, HeliusError
from mi.providers.helius_stream import (
    HeliusLogs,
    SignatureEvent,
    SubscriptionDisconnected,
)

_LOG = logging.getLogger(__name__)


class HistoryGap(RuntimeError):
    """The saved cursor could not be reconciled against finalized history."""


async def reconcile(
    address: str,
    history: HeliusClient,
    store: RedisIngestStore,
    *,
    page_size: int = 1000,
) -> None:
    """Replay through the entire cursor slot and checkpoint after successful publishing."""
    previous = await store.cursor(address)
    if previous is None:
        raise RuntimeError("Cannot reconcile an uninitialized ingest cursor")

    newest: Cursor | None = None
    before: str | None = None
    previous_slot: int | None = None
    page_ends: set[str] = set()
    anchor_found = previous.signature is None
    while True:
        records = await history.get_signatures_for_address(
            address, before=before, limit=page_size
        )
        reached_older_slot = False
        for row in records:
            signature, slot = row["signature"], row["slot"]
            if not isinstance(signature, str) or type(slot) is not int:
                raise HistoryGap("Invalid signature history record")
            if previous_slot is not None and slot > previous_slot:
                raise HistoryGap("Signature history is out of slot order")
            previous_slot = slot
            if slot < previous.slot:
                reached_older_slot = True
                break
            if signature == previous.signature and slot == previous.slot:
                anchor_found = True
            if newest is None:
                newest = Cursor(slot, signature)
            await store.publish(SignatureEvent(signature, slot, row["err"] is not None))

        if reached_older_slot or len(records) < page_size:
            break
        next_before = records[-1]["signature"]
        if not isinstance(next_before, str) or next_before in page_ends:
            raise HistoryGap("Signature history pagination did not advance")
        page_ends.add(next_before)
        before = next_before

    if not anchor_found:
        raise HistoryGap("Saved ingest signature is missing from finalized history")
    if newest is not None and (
        newest.slot > previous.slot or previous.signature is None
    ):
        await store.advance(address, previous, newest)


async def run_address(
    address: str,
    history: HeliusClient,
    logs: HeliusLogs,
    store: RedisIngestStore,
    *,
    reconcile_interval: float = 60,
) -> None:
    loop = asyncio.get_running_loop()
    delay = 1.0
    while True:
        try:
            if await store.cursor(address) is None:
                await store.initialize(address, Cursor(await history.get_slot()))
            async with logs.subscribe(address) as receive:
                await reconcile(address, history, store)
                reconcile_at = loop.time() + reconcile_interval
                while True:
                    remaining = reconcile_at - loop.time()
                    if remaining <= 0:
                        await reconcile(address, history, store)
                        delay = 1.0
                        reconcile_at = loop.time() + reconcile_interval
                        continue
                    try:
                        event = await asyncio.wait_for(receive(), timeout=remaining)
                    except TimeoutError:
                        continue
                    await store.publish(event)
        except HeliusCreditLimitError:
            raise
        except (SubscriptionDisconnected, HeliusError, HistoryGap) as error:
            _LOG.warning("Ingest for %s will reconnect: %s", address, error)
            await asyncio.sleep(min(30.0, delay * random.uniform(0.75, 1.25)))
            delay = min(30.0, delay * 2)
