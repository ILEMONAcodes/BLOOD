import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from mi.decode.pump import decode_transaction
from mi.wallets.accounting import WalletLedger
from mi.wallets.fifo import Lot, Position
from mi.wallets.metrics import evaluate_wallets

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


@pytest.mark.parametrize(
    ("program", "data", "inner", "remaining", "source", "priced", "verified"),
    [
        ("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb", "6utZwXoe9XTM", False, 1, 1, True, True),
        ("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "quQqSwhMaadAu", True, 1, 1, True, True),
        ("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "quQqSwhMaadAu", False, 0, 1, True, False),
        ("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb", "6utZwXoe9XTM", False, 1, 5, True, False),
        ("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb", "6utZwXoe9XTM", False, 1, 1, False, True),
    ],
    ids=["token-2022", "spl-checked-cpi", "amount-mismatch", "wrong-account", "unknown-basis"],
)
def test_wallet_burn_requires_matching_source_and_amount(
    program: str, data: str, inner: bool, remaining: int, source: int, priced: bool, verified: bool,
) -> None:
    ledger = WalletLedger("wallet")
    before = {"accountIndex": 1, "owner": "wallet", "mint": "mint", "uiTokenAmount": {"amount": "3"}}
    after = {**before, "uiTokenAmount": {"amount": str(remaining)}}
    keys = ["wallet", "account", "mint", program, "caller", "other-account"]
    ledger.apply("opening", {
        "slot": 1, "blockTime": 10,
        "transaction": {"signatures": ["opening"], "message": {"accountKeys": keys, "instructions": []}},
        "meta": {"err": None, "fee": 0, "preTokenBalances": [before], "postTokenBalances": [before]},
    })
    position = ledger.positions["mint"]
    if priced:
        position.reset_basis(0)
        position.acquire(Lot(3, 10, 10, "opening"))
    burn = {"programIdIndex": 3, "accounts": [source, 2, 0], "data": data, "stackHeight": 2 if inner else 1}
    payload: dict[str, object] = {
        "slot": 2, "blockTime": 11,
        "transaction": {"signatures": ["burn"], "message": {
            "accountKeys": keys, "instructions": [{"programIdIndex": 4}] if inner else [burn],
        }},
        "meta": {
            "err": None, "fee": 5, "preTokenBalances": [before], "postTokenBalances": [after],
            "innerInstructions": [{"index": 0, "instructions": [burn]}] if inner else [],
        },
    }
    ledger.apply("burn", payload)
    ledger.apply("burn", payload)

    assert position.amount == remaining
    assert position.sales == []
    assert ledger.unallocated_network_fees_lamports == 5
    assert ledger.reconciled_in_window == (verified and priced)
    if verified:
        (observed,) = ledger.burns["mint"]
        assert (observed.amount, observed.cost_lamports) == (2, 6 if priced else None)
        assert position.lots[0].cost_lamports == (4 if priced else None)
        metrics = evaluate_wallets({"wallet": ledger}, datetime.fromtimestamp(11, UTC))["wallet"].metrics
        assert metrics["priced_closed_trades"] == 0
        assert metrics["net_realized_known_pnl_lamports"] == (-11 if priced else -5)
    else:
        assert ledger.burns == {}
        assert len(ledger.issues) == 1


def test_jupiter_route_fees_increase_buy_basis_and_reduce_sale_proceeds() -> None:
    transactions = [
        json.loads((_FIXTURES / f"jupiter-route-{side}.json").read_text(), parse_float=Decimal)
        for side in ("buy", "add", "sell")
    ]
    evidence = [decode_transaction(payload) for payload in transactions]
    assert all(len(result.swaps) == 1 and not result.issues for result in evidence)
    swaps = [result.swaps[0] for result in evidence]
    assert [swap.routing_fee_lamports for swap in swaps] == [1_700_000, 170_000, 1_577_258]
    assert [swap.wallet_quote_transfer for swap in swaps] == [198_298_217, 19_829_824, 185_559_821]
    ledger = WalletLedger(swaps[0].wallet)
    for swap, payload in zip(swaps, transactions, strict=True):
        ledger.apply(swap.location.signature, payload)
    position = ledger.positions[swaps[0].mint]
    assert ledger.reconciled_in_window
    assert ledger.network_fees_lamports == 262_949
    assert position.amount == 0
    assert [(s.cost_lamports, s.proceeds_lamports, s.held_seconds) for s in position.sales] == [
        (200_096_931, 167_448_531, 433), (20_084_058, 16_454_031, 366),
    ]
    assert sum(s.pnl_lamports for s in position.sales if s.pnl_lamports is not None) == -36_278_427


@pytest.mark.parametrize("fault", ["unsupported_route", "wrong_fee_account", "missing_fee"])
def test_jupiter_route_without_verified_fee_evidence_is_unpriced(fault: str) -> None:
    payload = json.loads((_FIXTURES / "jupiter-route-buy.json").read_text(), parse_float=Decimal)
    (original,) = decode_transaction(payload).swaps
    index = original.location.instruction_index
    route = payload["transaction"]["message"]["instructions"][index]
    group = next(group for group in payload["meta"]["innerInstructions"] if group["index"] == index)
    if fault == "unsupported_route":
        route["data"] = ""
    elif fault == "wrong_fee_account":
        group["instructions"][0]["accounts"][1] = route["accounts"][3]
    else:
        group["instructions"].pop(0)
    (swap,) = decode_transaction(payload).swaps
    assert swap.routing_fee_lamports is None
    ledger = WalletLedger(swap.wallet)
    ledger.apply(swap.location.signature, payload)
    assert not ledger.reconciled_in_window
    assert ledger.positions[swap.mint].lots[0].cost_lamports is None
