import json
from decimal import Decimal
from pathlib import Path

import pytest

from mi.wallets.accounting import WalletLedger
from mi.wallets.fifo import Lot, Position

_FIXTURES = Path(__file__).parents[1] / "fixtures" / "pump"
_AUDIT = json.loads((_FIXTURES / "explorer-audit.json").read_text())
_TRADES = [
    (case["signature"], observation)
    for case in _AUDIT
    for observation in case["observations"]
    if observation["kind"] == "swap"
]
_ISOLATED_CURVE_EXIT = "8h4AGzG6"


def test_fifo_conserves_lamports_over_partial_exits_and_excludes_unknown_basis() -> None:
    position = Position()
    position.acquire(Lot(3, 10, 10, "buy-1"))
    position.acquire(Lot(4, 21, 11, "buy-2"))
    position.dispose(2, sale=True, proceeds=12, timestamp=15, signature="sell-1")
    position.dispose(3, sale=True, proceeds=15, timestamp=17, signature="sell-2")
    assert position.amount == 2
    assert list(position.lots) == [Lot(2, 11, 11, "buy-2")]
    assert [(sale.cost_lamports, sale.pnl_lamports, sale.held_seconds) for sale in position.sales] == [
        (6, 6, 5), (4, 1, 7), (10, 0, 6),
    ]

    position.dispose(1, signature="outgoing-transfer")
    position.acquire(Lot(3, None, 20, "incoming-transfer"))
    position.dispose(4, sale=True, proceeds=20, timestamp=21, signature="sell-3")
    assert position.amount == 0
    assert [(sale.amount, sale.cost_lamports, sale.proceeds_lamports, sale.pnl_lamports)
            for sale in position.sales[-2:]] == [(1, 6, 5, -1), (3, None, 15, None)]


@pytest.mark.parametrize(("signature", "trade"), _TRADES, ids=[signature[:8] for signature, _ in _TRADES])
def test_reconciles_explorer_checked_transactions(signature: str, trade: dict[str, object]) -> None:
    address, mint = trade["wallet"], trade["mint"]
    assert isinstance(address, str) and isinstance(mint, str)
    payload = json.loads((_FIXTURES / f"{signature}.json").read_text(), parse_float=Decimal)
    ledger = WalletLedger(address)
    ledger.apply(signature, payload)
    ledger.apply(signature, payload)
    position = ledger.positions[mint]
    assert position.amount == sum(
        int(row["uiTokenAmount"]["amount"]) for row in payload["meta"]["postTokenBalances"]
        if row.get("owner") == address and row["mint"] == mint
    )
    assert ledger.network_fees_lamports == payload["meta"]["fee"]
    amount = trade["wallet_base_transfer"]
    quote = trade["wallet_quote_transfer"]
    if trade["side"] == "buy":
        assert type(quote) is int
        assert position.lots[-1].amount == amount
        assert position.lots[-1].cost_lamports == quote + ledger.network_fees_lamports
    else:
        assert sum(sale.amount for sale in position.sales) == amount
        assert all(sale.pnl_lamports is None for sale in position.sales)
        if type(quote) is int:
            assert position.sales[0].proceeds_lamports == quote - ledger.network_fees_lamports
        elif signature.startswith(_ISOLATED_CURVE_EXIT):
            assert position.sales[0].proceeds_lamports == 12_133_848
        else:
            assert position.sales[0].proceeds_lamports is None
            assert ledger.unallocated_network_fees_lamports == ledger.network_fees_lamports


def test_balance_gap_resets_preexisting_basis_and_failed_fee_is_unallocated() -> None:
    signature, entry = _TRADES[0]
    payload = json.loads((_FIXTURES / f"{signature}.json").read_text())
    wallet, mint = entry["wallet"], entry["mint"]
    ledger = WalletLedger(wallet)
    ledger.apply(signature, payload)
    owned = next(row for row in payload["meta"]["postTokenBalances"] if row["owner"] == wallet)
    owned["uiTokenAmount"]["amount"] = "100"
    payload["transaction"]["signatures"][0] = "simulated-movement"
    payload["meta"]["preTokenBalances"] = payload["meta"]["postTokenBalances"]
    payload["transaction"]["message"]["instructions"] = []
    payload["meta"]["innerInstructions"] = []
    ledger.apply("simulated-movement", payload)
    assert list(ledger.positions[mint].lots) == [Lot(100, None, None, None)]
    assert any("Balance gap" in reason for _, reason in ledger.issues)

    payload["transaction"]["signatures"][0] = "failed"
    payload["meta"]["err"] = {"InstructionError": [0, "fixture"]}
    ledger.apply("failed", payload)
    assert ledger.positions[mint].amount == 100
    assert ledger.unallocated_network_fees_lamports == 2 * payload["meta"]["fee"]
