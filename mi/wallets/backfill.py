import json
import logging
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mi.db.models import (
    PendingWalletSignature,
    Wallet,
    WalletBackfill,
    WalletHistoryTransaction,
)
from mi.db.repositories import insert_once
from mi.providers.helius import HeliusClient, HeliusCreditLimitError, HeliusError

_LOG = logging.getLogger(__name__)
_SOURCE = "helius_finalized_address_history"
_PAGE_SIZE = 100


class HistoryEvidenceError(ValueError):
    """The provider's evidence is insufficient to advance the checkpoint."""


@dataclass(frozen=True, slots=True)
class BackfillResult:
    status: str
    reason: str | None
    estimated_credits: int


def exact_transaction_json(value: object) -> str:
    """Keep RPC JSON numbers exact, including Decimal display fields."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return "{" + ",".join(f"{json.dumps(key)}:{exact_transaction_json(item)}" for key, item in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ",".join(exact_transaction_json(item) for item in value) + "]"
    return json.dumps(value, allow_nan=False)


def _signature_page(job: WalletBackfill, rows: list[dict[str, object]]) -> list[PendingWalletSignature]:
    page: list[PendingWalletSignature] = []
    previous_slot = job.before_slot
    seen = {job.before_signature}
    for row in rows:
        signature, slot = row["signature"], row["slot"]
        assert isinstance(signature, str) and isinstance(slot, int)
        if signature in seen or slot >= 2**63 or (previous_slot is not None and slot > previous_slot):
            raise HistoryEvidenceError("Wallet history pagination did not advance consistently")
        if row.get("confirmationStatus") not in (None, "finalized"):
            raise HistoryEvidenceError("Wallet history page included a non-finalized signature")
        seen.add(signature)
        previous_slot = slot
        index = row.get("transactionIndex")
        if index is not None and (type(index) is not int or not 0 <= index < 2**32):
            raise HistoryEvidenceError("Wallet history page included an invalid transaction index")
        page.append({
            "signature": signature, "slot": slot, "failed": row["err"] is not None, "transaction_index": index,
        })
    return page


def finalized_transaction_keys(entry: PendingWalletSignature, payload: dict[str, object]) -> list[str]:
    transaction = payload.get("transaction")
    meta = payload.get("meta")
    if not isinstance(transaction, dict) or not isinstance(meta, dict) or "err" not in meta:
        raise HistoryEvidenceError("Finalized transaction metadata is missing")
    signatures = transaction.get("signatures")
    if (
        not isinstance(signatures, list) or signatures[:1] != [entry["signature"]]
        or payload.get("slot") != entry["slot"] or (meta["err"] is not None) != entry["failed"]
    ):
        raise HistoryEvidenceError("Finalized transaction identity or status did not match the signature page")
    message = transaction.get("message")
    if not isinstance(message, dict) or not isinstance(message.get("accountKeys"), list):
        raise HistoryEvidenceError("Finalized transaction account keys are missing")
    addresses = message["accountKeys"]
    loaded = meta.get("loadedAddresses")
    if isinstance(loaded, dict):
        for key in ("writable", "readonly"):
            entries = loaded.get(key)
            if isinstance(entries, list):
                addresses = addresses + entries
    if any(not isinstance(key, str) for key in addresses):
        raise HistoryEvidenceError("Finalized transaction account keys are invalid")
    return [key for key in addresses if isinstance(key, str)]


async def _save_transaction(
    session: AsyncSession,
    job: WalletBackfill,
    helius: HeliusClient,
    address: str,
    entry: PendingWalletSignature,
) -> None:
    lookup = select(WalletHistoryTransaction).where(
        WalletHistoryTransaction.wallet_id == job.wallet_id,
        WalletHistoryTransaction.signature == entry["signature"],
    )
    saved = await session.scalar(lookup)
    if saved is None:
        payload = await helius.get_transaction(entry["signature"])
        if payload is None:
            raise HistoryEvidenceError("Finalized transaction payload unavailable")
        if address not in finalized_transaction_keys(entry, payload):
            raise HistoryEvidenceError("Finalized transaction did not reference the requested wallet")
        inserted = await insert_once(
            session, WalletHistoryTransaction, wallet_id=job.wallet_id, **entry,
            source=_SOURCE, confidence=Decimal(1), payload_json=exact_transaction_json(payload),
        )
        if inserted is not None:
            return
        saved = (await session.scalars(lookup)).one()
    if saved.slot != entry["slot"] or saved.failed != entry["failed"]:
        raise HistoryEvidenceError("Stored transaction conflicts with the finalized signature page")
    if entry["transaction_index"] is not None:
        if saved.transaction_index is not None and saved.transaction_index != entry["transaction_index"]:
            raise HistoryEvidenceError("Stored transaction index conflicts with the finalized signature page")
        saved.transaction_index = entry["transaction_index"]


async def _advance(
    session: AsyncSession, job: WalletBackfill, helius: HeliusClient, address: str,
) -> None:
    if job.pending:
        await _save_transaction(session, job, helius, address, job.pending[0])
        job.pending = job.pending[1:]
    else:
        rows = await helius.get_signatures_for_address(
            address, before=job.before_signature, limit=_PAGE_SIZE, min_context_slot=job.end_slot,
        )
        if not rows:
            raise HistoryEvidenceError("Provider history ended before the lower slot boundary was observed")
        page = _signature_page(job, rows)
        tail = page[-1]
        job.before_signature = tail["signature"]
        job.before_slot = tail["slot"]
        job.reached_lower_bound = tail["slot"] < job.start_slot
        job.pending = [entry for entry in page if job.start_slot <= entry["slot"] <= job.end_slot]
    job.status = "complete" if job.reached_lower_bound and not job.pending else "partial"
    job.reason = None


async def backfill_wallet(
    sessions: async_sessionmaker[AsyncSession],
    helius: HeliusClient,
    *,
    address: str,
    start_slot: int,
    end_slot: int,
) -> BackfillResult:
    if not 0 <= start_slot <= end_slot < 2**63:
        raise ValueError("Expected a valid inclusive wallet backfill slot range")
    async with sessions.begin() as session:
        wallet_id = await session.scalar(select(Wallet.id).where(Wallet.address == address))
        if wallet_id is None:
            raise ValueError("Discover or register the wallet before backfilling it")
        await insert_once(
            session, WalletBackfill, wallet_id=wallet_id, start_slot=start_slot, end_slot=end_slot,
            source=_SOURCE, confidence=Decimal(1),
        )

    while True:
        # Serialize one checkpoint transition at a time. The transaction evidence
        # and the pending page advance commit together.
        async with sessions.begin() as session:
            job = (await session.scalars(select(WalletBackfill).where(
                WalletBackfill.wallet_id == wallet_id,
                WalletBackfill.start_slot == start_slot,
                WalletBackfill.end_slot == end_slot,
            ).with_for_update())).one()
            if job.status == "complete":
                return BackfillResult(job.status, job.reason, helius.estimated_credits)
            try:
                await _advance(session, job, helius, address)
            except HeliusCreditLimitError:
                if job.status == "partial":
                    job.reason = "RPC credit budget exhausted"
                return BackfillResult(job.status, job.reason, helius.estimated_credits)
            except (HeliusError, HistoryEvidenceError) as error:
                _LOG.warning("%s", error)
                job.status = "uncertain"
                job.reason = str(error)
                return BackfillResult(job.status, job.reason, helius.estimated_credits)
