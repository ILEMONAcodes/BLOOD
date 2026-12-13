"""Start a bounded cloud audit window from a finalized public wallet trade."""

import argparse
import asyncio
import json
import logging
import re

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mi.core.config import Settings
from mi.core.logging import redact_logs
from mi.db.connection import database_url
from mi.decode.pump import decode_transaction
from mi.providers.helius import HeliusClient
from mi.wallets.backfill import backfill_wallet, finalized_transaction_keys
from mi.wallets.discovery import record_swap_candidate
from mi.wallets.report import WalletHistoryUnavailable, reconstruct_wallet

_LOG = logging.getLogger(__name__)
_SIGNATURE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{64,88}")


def audit_window(rows: list[dict[str, object]], samples: int) -> tuple[int, int]:
    slots: list[int] = []
    for row in rows:
        slot = row.get("slot")
        if type(slot) is not int or slot < 0 or (slots and slot > slots[-1]):
            raise ValueError("Signature history is missing or not in descending slot order")
        slots.append(slot)
    if len(slots) < 2:
        raise ValueError("Two or more observed transactions are required to bound the review")
    # The lower anchor stays outside the included slots. Avoid cutting a slot
    # in half when several transactions share the target window boundary.
    last_included = slots[min(samples, len(slots) - 1) - 1]
    anchor = next((slot for slot in slots if slot < last_included), None)
    if anchor is None:
        raise ValueError("No earlier signature was returned to anchor the review")
    return anchor + 1, slots[0]


def fixed_audit_window(start_slot: int | None, end_slot: int | None) -> tuple[int, int] | None:
    if start_slot is None and end_slot is None:
        return None
    if start_slot is None or end_slot is None or not 0 <= start_slot <= end_slot < 2**63:
        raise ValueError("Supply both --start-slot and --end-slot as a valid inclusive slot range")
    return start_slot, end_slot


async def audit_wallet(
    sessions: async_sessionmaker[AsyncSession], helius: HeliusClient, signature: str, samples: int,
    *, start_slot: int | None = None, end_slot: int | None = None,
) -> dict[str, object]:
    if not _SIGNATURE.fullmatch(signature) or not 1 <= samples <= 25:
        raise ValueError("Expected a public transaction signature and sample count between 1 and 25")
    window = fixed_audit_window(start_slot, end_slot)
    transaction = await helius.get_transaction(signature)
    if transaction is None:
        raise ValueError("The seed transaction is unavailable at finalized commitment")
    slot = transaction["slot"]
    assert type(slot) is int
    finalized_transaction_keys(
        {"signature": signature, "slot": slot, "failed": False, "transaction_index": None},
        transaction,
    )
    evidence = decode_transaction(transaction)
    if len({swap.wallet for swap in evidence.swaps}) != 1 or evidence.issues:
        raise ValueError("The seed transaction must identify one verified Pump wallet")
    swap = evidence.swaps[0]
    wallet = swap.wallet
    async with sessions.begin() as session:
        await record_swap_candidate(session, swap)

    if window is None:
        rows = await helius.get_signatures_for_address(wallet, limit=samples + 10)
        window = audit_window(rows, samples)
    start_slot, end_slot = window
    backfill = await backfill_wallet(sessions, helius, address=wallet, start_slot=start_slot, end_slot=end_slot)
    report: dict[str, object] = {
        "wallet": wallet, "seed_signature": signature, "start_slot": start_slot, "end_slot": end_slot,
        "history_status": backfill.status, "history_reason": backfill.reason,
        "estimated_credits": backfill.estimated_credits, "manual_review": "pending",
    }
    if backfill.status == "complete":
        try:
            async with sessions() as session:
                report["accounting"] = await reconstruct_wallet(session, wallet, start_slot, end_slot)
        except WalletHistoryUnavailable as error:
            report["accounting_reason"] = str(error)
    return report


async def _run(
    settings: Settings, signature: str, samples: int, *, start_slot: int | None, end_slot: int | None,
) -> None:
    engine = create_async_engine(database_url(settings), hide_parameters=True)
    try:
        async with httpx.AsyncClient() as http:
            report = await audit_wallet(
                async_sessionmaker(engine), HeliusClient(http, settings), signature, samples,
                start_slot=start_slot, end_slot=end_slot,
            )
        print(json.dumps(report, indent=2))
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare a public wallet history for manual accounting review")
    parser.add_argument("--seed-signature", required=True)
    parser.add_argument("--samples", type=int, default=10, help="Recent transaction target when slots are omitted")
    parser.add_argument("--start-slot", type=int, help="First slot in an inclusive historical range")
    parser.add_argument("--end-slot", type=int, help="Last slot in an inclusive historical range")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    try:
        settings = Settings.from_env()
    except ValueError as error:
        _LOG.error("%s", error)
        raise SystemExit(1) from None
    with redact_logs(settings.secret_values()):
        try:
            asyncio.run(_run(
                settings, args.seed_signature, args.samples, start_slot=args.start_slot, end_slot=args.end_slot,
            ))
        except Exception:
            _LOG.exception("Wallet audit preparation failed")
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
