from datetime import UTC, datetime
from decimal import Decimal

import pytest

from mi.wallets.accounting import ClosedTrade, NetworkExpense, WalletLedger
from mi.wallets.fifo import Disposal
from mi.wallets.metrics import evaluate_wallets

_AS_OF = datetime(2026, 12, 12, tzinfo=UTC)
_EPOCH = 1_786_000_000
_DAY = 86_400


def _ledger(address: str, pnls: list[int], *, start: int = _EPOCH + 65 * _DAY) -> WalletLedger:
    ledger = WalletLedger(address)
    for index, pnl in enumerate(pnls):
        timestamp = start + index * _DAY
        # One execution can match two FIFO lots. Counting both as trades inflates the sample.
        lots = (
            Disposal(str(index), 1, 50, 50, 0, 60),
            Disposal(str(index), 2, 50, 50 + pnl, pnl, 150),
        )
        ledger.performance.append(ClosedTrade(timestamp, lots))
        ledger.trade_activity.add(timestamp)
        ledger.latest_transaction_at = timestamp
    return ledger


def test_wins_are_capped_and_minimum_sample_blocks_one_lucky_trade() -> None:
    steady = _ledger("steady", [20, 20, -10] * 20)
    assert steady.latest_transaction_at is not None
    steady.performance.append(NetworkExpense(steady.latest_transaction_at, 7))
    steady.unallocated_network_fees_lamports = 7
    lottery = _ledger("lottery", [-10] * 59 + [100_000])
    one_trade = _ledger("one_trade", [1_000_000])
    results = evaluate_wallets({ledger.address: ledger for ledger in (lottery, steady, one_trade)}, _AS_OF)

    stable = results["steady"]
    assert stable.score is not None and stable.score <= Decimal(90)
    lottery_score = results["lottery"].score
    assert lottery_score is not None and lottery_score < stable.score
    assert results["lottery"].metrics["net_realized_known_pnl_lamports"] == 99_410
    assert results["lottery"].metrics["net_pnl_without_best_three_lamports"] == -590
    assert results["one_trade"].score is None
    assert "Fewer than 50 priced closed trades" in results["one_trade"].reasons
    assert stable.metrics["priced_closed_trades"] == 60
    assert stable.metrics["median_holding_seconds"] == 120
    assert stable.metrics["net_realized_known_pnl_lamports"] == 593
    assert stable.metrics["profit_factor_after_unallocated_fees"] == Decimal("3.864734299516908212560386473429951690821")
    assert stable.metrics["realized_drawdown_lamports"] == 17
    assert stable.metrics["median_trade_return"] == Decimal("0.20")
    assert stable.components["copyability"] is None and stable.metrics["achievable_latency_seconds"] is None

    # Raising the largest win again does not change its score or the peer prior.
    more_lucky = _ledger("lottery", [-10] * 59 + [10_000_000])
    rerun = evaluate_wallets({"steady": steady, "lottery": more_lucky}, _AS_OF)
    assert rerun["lottery"].score == results["lottery"].score
    assert rerun["steady"].score == stable.score


def test_uncertain_and_inactive_wallets_stay_visible_without_scores() -> None:
    inactive = _ledger("inactive", [20] * 60, start=_EPOCH)
    uncertain = _ledger("uncertain", [20] * 60)
    uncertain.issues.append(("fixture-signature", "Balance gap"))
    uncertain.missing_transaction_time = True
    empty = WalletLedger("empty")
    results = evaluate_wallets({ledger.address: ledger for ledger in (inactive, uncertain, empty)}, _AS_OF)
    assert set(results) == {"inactive", "uncertain", "empty"}
    assert all(result.score is None for result in results.values())
    assert "inactive" in results["inactive"].flags
    assert results["inactive"].metrics["net_realized_known_pnl_lamports"] == 1_200
    assert "Accounting evidence is uncertain" in results["uncertain"].reasons
    assert "Transaction timestamps are incomplete" in results["uncertain"].reasons
    assert results["empty"].metrics["win_rate"] is None


def test_recency_flag_and_point_in_time_boundary() -> None:
    wallet = _ledger("slowing", [20] * 40 + [-10] * 20)
    result = evaluate_wallets({"slowing": wallet}, _AS_OF)["slowing"]
    assert result.score is not None and "recent_underperformance" in result.flags
    recent = result.metrics["recent_net_realized_pnl_lamports"]
    assert isinstance(recent, int) and recent < 0
    with pytest.raises(ValueError, match="precedes a transaction"):
        evaluate_wallets({"slowing": wallet}, datetime(2026, 8, 1, tzinfo=UTC))
