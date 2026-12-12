import hashlib
import json
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mi.db.models import Wallet, WalletScore
from mi.db.repositories import insert_once
from mi.wallets.accounting import WalletLedger
from mi.wallets.metrics import FORMULA_VERSION, WalletScoreResult, evaluate_wallets
from mi.wallets.report import WalletHistoryUnavailable, load_wallet_ledger


async def record_wallet_scores(
    session: AsyncSession, addresses: list[str], start_slot: int, end_slot: int, as_of: datetime,
) -> dict[str, object]:
    if as_of.utcoffset() is None:
        raise ValueError("Score timestamp requires a timezone")
    as_of = as_of.astimezone(UTC)
    cohort = sorted(set(addresses))
    wallets = await session.execute(select(Wallet.address, Wallet.id).where(Wallet.address.in_(cohort)))
    ids = {address: wallet_id for address, wallet_id in wallets.tuples()}
    ledgers: dict[str, WalletLedger] = {}
    unavailable = {}
    for address in cohort:
        try:
            _, ledgers[address] = await load_wallet_ledger(session, address, start_slot, end_slot)
        except WalletHistoryUnavailable as error:
            unavailable[address] = WalletScoreResult({}, None, {}, [str(error)], [], None)
    results = evaluate_wallets(ledgers, as_of) | unavailable
    context = {
        "formula_version": FORMULA_VERSION, "start_slot": start_slot, "end_slot": end_slot,
        "as_of": as_of.isoformat(), "cohort": cohort, "purpose": "research",
        "copyability_points_withheld": 10,
    }
    reports = {}
    for address in cohort:
        result = results[address]
        raw = json.dumps({**context, "wallet": address, **asdict(result)}, default=str, sort_keys=True)
        report = json.loads(raw)
        reports[address] = report
        if address in ids:
            await insert_once(
                session, WalletScore, wallet_id=ids[address], start_slot=start_slot, end_slot=end_slot,
                formula_version=FORMULA_VERSION, as_of=as_of, score=result.score,
                result_digest=hashlib.sha256(raw.encode()).hexdigest(),
                source="wallet_fifo_research", confidence=Decimal(result.score is not None), report=report,
            )
    return {**context, "wallets": reports}
