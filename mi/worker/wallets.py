import logging
import re
from collections import defaultdict
from decimal import Decimal, localcontext
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mi.db.models import (
    PendingWalletSignature,
    Wallet,
    WalletActivity,
    WalletFeedObservation,
    WalletHistoryTransaction,
)
from mi.db.repositories import insert_once
from mi.decode.pump import DecodedSwap, DecodeError, decode_transaction
from mi.ingest.consumer import SignatureConsumer, StreamEntry
from mi.providers.helius import HeliusClient, HeliusCreditLimitError, HeliusError
from mi.wallets.accounting import ObservedWalletActivity, inspect_wallet_activity
from mi.wallets.backfill import (
    HistoryEvidenceError,
    exact_transaction_json,
    finalized_transaction_keys,
)
from mi.wallets.discovery import store_finalized_swap

_LOG = logging.getLogger(__name__)
_SOURCE = "finalized_wallet_monitor"
_SIGNATURE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{64,88}")


async def register_monitored_wallets(session: AsyncSession, addresses: tuple[str, ...]) -> dict[str, UUID]:
    for address in sorted(set(addresses)):
        await insert_once(session, Wallet, address=address, source="monitor configuration", confidence=Decimal(0))
    rows = await session.execute(select(Wallet.address, Wallet.id).where(Wallet.address.in_(addresses)))
    return {address: wallet_id for address, wallet_id in rows.tuples()}


def _signature(fields: dict[str, str]) -> PendingWalletSignature | None:
    signature = fields.get("signature", "")
    slot = fields.get("slot", "")
    failed = fields.get("failed")
    if (
        fields.get("source") != "helius" or fields.get("commitment") != "finalized"
        or not _SIGNATURE.fullmatch(signature) or failed not in ("0", "1")
        or not (1 <= len(slot) <= 19 and slot.isascii() and slot.isdecimal()) or int(slot) >= 2**63
    ):
        return None
    return {"signature": signature, "slot": int(slot), "failed": failed == "1", "transaction_index": None}


async def archive_entry(
    sessions: async_sessionmaker[AsyncSession], helius: HeliusClient, wallets: dict[str, UUID],
    stream_key: str, entry: StreamEntry,
) -> None:
    entry_id, fields = entry
    async with sessions() as session:
        archived = await session.scalar(select(WalletFeedObservation.id).where(
            WalletFeedObservation.stream_key == stream_key, WalletFeedObservation.entry_id == entry_id,
        ))
        if archived is not None:
            return

    signature = _signature(fields)
    baseline = {"stream_key": stream_key, "entry_id": entry_id, "source": _SOURCE}
    if signature is None:
        async with sessions.begin() as session:
            await insert_once(
                session, WalletFeedObservation, **baseline, status="rejected",
                issues=["Invalid finalized signature stream fields"], confidence=Decimal(0),
            )
        _LOG.warning("Rejected malformed wallet feed entry %s", entry_id)
        return

    payload = await helius.get_transaction(signature["signature"])
    if payload is None:
        raise HistoryEvidenceError("Finalized wallet feed transaction is unavailable")
    keys = finalized_transaction_keys(signature, payload)
    interested = wallets.keys() & set(keys)
    serialized = exact_transaction_json(payload)

    trades: dict[str, list[DecodedSwap]] = defaultdict(list)
    issues: list[str] = []
    if interested and not signature["failed"]:
        try:
            decoded = decode_transaction(payload)
            for swap in decoded.swaps:
                if swap.wallet in interested:
                    trades[swap.wallet].append(swap)
            issues.extend(issue.reason for issue in decoded.issues)
        except DecodeError:
            issues.append("Finalized wallet transaction could not be decoded")

    assessed: dict[str, list[ObservedWalletActivity]] = {}
    for address in sorted(interested):
        events, wallet_issues = inspect_wallet_activity(payload, address, trades[address])
        assessed[address] = events
        issues.extend(wallet_issues)
    async with sessions.begin() as session:
        archived = await insert_once(
            session, WalletFeedObservation, **baseline, signature=signature["signature"], slot=signature["slot"],
            status="processed", issues=sorted(set(issues)), payload_json=serialized, confidence=Decimal(1),
        )
        if archived is None:
            return

        for address in sorted(interested):
            wallet_id = wallets[address]
            await insert_once(
                session, WalletHistoryTransaction, wallet_id=wallet_id, **signature,
                source=_SOURCE, confidence=Decimal(1), payload_json=serialized,
            )
            for event in assessed[address]:
                swap_id = await store_finalized_swap(session, event.swap)
                amount = event.swap.wallet_base_transfer
                with localcontext(prec=40):
                    price = Decimal(event.quote_lamports) / amount if event.quote_lamports is not None else None
                await insert_once(
                    session, WalletActivity, wallet_id=wallet_id, swap_id=swap_id, kind=event.kind,
                    token_amount=amount, quote_lamports=event.quote_lamports, price_lamports_per_unit=price,
                    reason=event.reason, source=_SOURCE, confidence=Decimal("0.5") if issues else Decimal(1),
                )


async def consume_batch(
    consumer: SignatureConsumer,
    sessions: async_sessionmaker[AsyncSession],
    helius: HeliusClient,
    wallets: dict[str, UUID],
    *,
    block_ms: int = 2_000,
) -> None:
    for entry in await consumer.read(block_ms=block_ms):
        try:
            await archive_entry(sessions, helius, wallets, consumer.stream_key, entry)
        except HeliusCreditLimitError:
            raise
        except (HeliusError, HistoryEvidenceError) as error:
            _LOG.warning("Wallet feed entry %s remains pending. %s", entry[0], error)
            continue
        await consumer.release(entry[0])
