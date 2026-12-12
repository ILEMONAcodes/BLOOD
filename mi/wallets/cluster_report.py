import hashlib
import json
from dataclasses import asdict
from decimal import Decimal
from itertools import groupby

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mi.db.models import (
    Wallet,
    WalletBackfill,
    WalletClusterRun,
    WalletHistoryTransaction,
)
from mi.db.repositories import insert_once
from mi.decode.pump import (
    DecodedSolTransfer,
    DecodedSwap,
    DecodeError,
    decode_transaction,
)
from mi.wallets.clustering import (
    RULE_VERSION,
    cluster_wallets,
    independent_confirmations,
)


async def record_wallet_clusters(
    session: AsyncSession,
    addresses: set[str],
    start_slot: int,
    end_slot: int,
    *,
    service_addresses: set[str],
    reviewed_funders: set[str],
) -> dict[str, object]:
    if len(addresses) < 2 or not 0 <= start_slot <= end_slot < 2**63:
        raise ValueError("Clustering requires at least two wallets and a valid inclusive slot window")
    if not service_addresses.isdisjoint(reviewed_funders):
        raise ValueError("An address cannot be both an excluded service and a reviewed non-service funder")
    wallets = await session.execute(
        select(Wallet.address, Wallet.id)
        .join(WalletBackfill, WalletBackfill.wallet_id == Wallet.id)
        .where(
            Wallet.address.in_(addresses), WalletBackfill.start_slot == start_slot,
            WalletBackfill.end_slot == end_slot, WalletBackfill.status == "complete",
        )
    )
    ids = {address: wallet_id for address, wallet_id in wallets.tuples()}
    if missing := addresses - ids.keys():
        raise ValueError(f"Complete address history required for selected wallets: {', '.join(sorted(missing))}")

    history = await session.scalars(
        select(WalletHistoryTransaction)
        .where(WalletHistoryTransaction.wallet_id.in_(ids.values()), WalletHistoryTransaction.slot.between(
            start_slot, end_slot,
        ))
        .order_by(WalletHistoryTransaction.signature, WalletHistoryTransaction.wallet_id)
    )
    swaps: list[DecodedSwap] = []
    transfers: list[DecodedSolTransfer] = []
    issues: dict[str, list[str]] = {}
    for signature, copies in groupby(history, key=lambda row: row.signature):
        row = next(copies)
        try:
            payload = json.loads(row.payload_json, parse_float=Decimal)
            conflict = any(
                copy.slot != row.slot or copy.failed != row.failed
                or json.loads(copy.payload_json, parse_float=Decimal) != payload
                for copy in copies
            )
        except ValueError:
            issues[signature] = ["Stored transaction JSON is invalid"]
            continue
        if conflict:
            issues[signature] = ["Wallet histories disagree on the finalized transaction"]
            continue
        if not isinstance(payload, dict) or payload.get("slot") != row.slot:
            issues[signature] = ["Stored slot does not match finalized payload"]
            continue
        wire, meta = payload.get("transaction"), payload.get("meta")
        if (
            not isinstance(wire, dict) or not isinstance(wire.get("signatures"), list)
            or wire["signatures"][:1] != [signature] or not isinstance(meta, dict)
            or "err" not in meta or (meta["err"] is not None) != row.failed
        ):
            issues[signature] = ["Stored signature or status does not match finalized payload"]
            continue
        try:
            decoded = decode_transaction(payload)
        except DecodeError:
            issues[signature] = ["Finalized transaction could not be decoded"]
            continue
        if decoded.issues:
            issues[signature] = sorted({issue.reason for issue in decoded.issues})
        swaps.extend(decoded.swaps)
        transfers.extend(decoded.standalone_sol_transfers)

    result = cluster_wallets(
        addresses, swaps, transfers, service_addresses=service_addresses, reviewed_funders=reviewed_funders,
    )
    output = {
        "rule_version": RULE_VERSION, "start_slot": start_slot, "end_slot": end_slot,
        "purpose": "research", "wallets": sorted(addresses), "reviewed_non_service_funders": sorted(reviewed_funders),
        "confirmations": independent_confirmations(addresses, result) if not issues else None,
        "issues": issues, **asdict(result),
    }
    raw = json.dumps(output, default=str, sort_keys=True)
    report: dict[str, object] = json.loads(raw)
    await insert_once(
        session, WalletClusterRun, start_slot=start_slot, end_slot=end_slot, rule_version=RULE_VERSION,
        result_digest=hashlib.sha256(raw.encode()).hexdigest(), source="finalized_wallet_history",
        confidence=Decimal(not issues), report=report,
    )
    return report
