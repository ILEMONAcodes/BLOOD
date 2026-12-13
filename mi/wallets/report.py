import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import groupby

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mi.db.models import (
    QuoteSnapshot,
    Token,
    Wallet,
    WalletBackfill,
    WalletHistoryTransaction,
)
from mi.wallets.accounting import WalletLedger
from mi.wallets.fifo import Position

_QUOTE_MAX_AGE = timedelta(seconds=5)


async def _mark(
    session: AsyncSession,
    address: str,
    mint: str,
    position: Position,
    as_of: datetime,
) -> QuoteSnapshot | None:
    if position.amount == 0 or any(lot.cost_lamports is None for lot in position.lots):
        return None
    matches = await session.scalars(
        select(QuoteSnapshot)
        .join(Token, Token.id == QuoteSnapshot.token_id)
        .where(
            Token.mint == mint, QuoteSnapshot.input_amount == position.amount, QuoteSnapshot.taker == address,
            QuoteSnapshot.status == "buildable",
            QuoteSnapshot.observed_at <= as_of, QuoteSnapshot.observed_at >= as_of - _QUOTE_MAX_AGE,
            QuoteSnapshot.min_out_amount > 0, QuoteSnapshot.min_out_amount <= QuoteSnapshot.out_amount,
        )
        .order_by(QuoteSnapshot.observed_at.desc(), QuoteSnapshot.id)
        .limit(1)
    )
    return matches.one_or_none()


class WalletHistoryUnavailable(ValueError):
    """The requested wallet window cannot be reconstructed."""


async def load_wallet_ledger(
    session: AsyncSession,
    address: str,
    start_slot: int,
    end_slot: int,
) -> tuple[WalletBackfill, WalletLedger]:
    window = await session.scalar(
        select(WalletBackfill)
        .join(Wallet, Wallet.id == WalletBackfill.wallet_id)
        .where(Wallet.address == address, WalletBackfill.start_slot == start_slot, WalletBackfill.end_slot == end_slot)
    )
    if window is None or window.status != "complete":
        raise WalletHistoryUnavailable(
            "FIFO reconstruction requires a complete address-history backfill for the requested window"
        )
    rows = await session.scalars(
        select(WalletHistoryTransaction)
        .where(
            WalletHistoryTransaction.wallet_id == window.wallet_id,
            WalletHistoryTransaction.slot.between(start_slot, end_slot),
        )
        .order_by(WalletHistoryTransaction.slot, WalletHistoryTransaction.transaction_index)
    )
    ledger = WalletLedger(address)
    for slot, group in groupby(rows, key=lambda row: row.slot):
        transactions = list(group)
        indexes = {row.transaction_index for row in transactions}
        if len(transactions) > 1 and (None in indexes or len(indexes) != len(transactions)):
            raise WalletHistoryUnavailable(f"Block transaction order is unavailable for slot {slot}")
        for row in transactions:
            payload = json.loads(row.payload_json, parse_float=Decimal)
            if not isinstance(payload, dict) or payload.get("slot") != row.slot:
                raise WalletHistoryUnavailable("Stored transaction slot does not match its payload")
            ledger.apply(row.signature, payload)
    return window, ledger


async def reconstruct_wallet(
    session: AsyncSession,
    address: str,
    start_slot: int,
    end_slot: int,
) -> dict[str, object]:
    window, ledger = await load_wallet_ledger(session, address, start_slot, end_slot)
    as_of = datetime.fromtimestamp(ledger.observed_at, UTC) if ledger.observed_at is not None else None
    positions = {}
    for mint, position in sorted(ledger.positions.items()):
        burns = ledger.burns.get(mint, [])
        if not position.amount and not position.sales and not burns:
            continue
        mark = await _mark(session, address, mint, position, as_of) if as_of is not None else None
        available = [sale.pnl_lamports for sale in position.sales if sale.pnl_lamports is not None]
        known_basis = sum(lot.cost_lamports for lot in position.lots if lot.cost_lamports is not None)
        unknown_basis = sum(lot.amount for lot in position.lots if lot.cost_lamports is None)
        unpriced_sales = sum(sale.amount for sale in position.sales if sale.pnl_lamports is None)
        positions[mint] = {
            "amount": position.amount,
            "open_known_cost_lamports": known_basis,
            "open_unknown_cost_amount": unknown_basis,
            "realized_known_pnl_lamports": sum(available) if available else None,
            "unpriced_sale_amount": unpriced_sales,
            "unrealized_pnl_lamports": (
                mark.min_out_amount - known_basis if mark is not None and mark.min_out_amount is not None else None
            ),
            "valuation_quote_id": str(mark.id) if mark is not None else None,
            "lots": [asdict(lot) for lot in position.lots],
            "sales": [asdict(sale) for sale in position.sales],
            "burns": [asdict(burn) for burn in burns],
        }
    return {
        "wallet": address,
        "start_slot": start_slot,
        "end_slot": end_slot,
        "backfill_status": window.status,
        "accounting_status": "reconciled_in_window" if ledger.reconciled_in_window else "uncertain",
        "as_of_last_wallet_transaction": as_of.isoformat() if as_of is not None else None,
        "network_fees_lamports": ledger.network_fees_lamports,
        "unallocated_network_fees_lamports": ledger.unallocated_network_fees_lamports,
        "issues": [{"signature": signature, "reason": reason} for signature, reason in ledger.issues],
        "positions": positions,
    }
