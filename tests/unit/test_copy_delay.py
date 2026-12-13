from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from mi.backtest.delay import Limits, Quote, QuoteArchive, Side, Signal, replay

_START = datetime(2026, 12, 13, tzinfo=UTC)
_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
_OTHER = "So11111111111111111111111111111111111111113"
_LIMITS = Limits(10_000, 1_000, 1_020, 2_100, 2, 2_500)


def _at(seconds: int) -> datetime:
    return _START + timedelta(seconds=seconds)


def _signal(second: int, side: Side, *, received: int | None = None, mint: str = _MINT) -> Signal:
    return Signal("ranked", mint, side, second, f"{side}-{second}", 0, None,
                  _at(second), _at(second + 1 if received is None else received))


def _quote(second: int, side: Side, amount: int, minimum: int, *,
           size: int | None = None, mint: str = _MINT) -> Quote:
    return Quote(
        reference=f"{mint[:6]}-{second}-{side}-{size}", observed_at=_at(second), mint=mint, side=side,
        input_amount=size if size is not None else 1000 if side == "buy" else 100,
        status="buildable", out_amount=amount, min_out_amount=minimum,
        fee_lamports=10 if side == "buy" else 5,
    )


def test_costed_replay_removes_best_three_closed_trades() -> None:
    signals = []
    quotes = []
    for index, pnl in enumerate((100, 200, 300, 400, -100)):
        tick = index * 30
        signals.extend([_signal(tick, "buy"), _signal(tick + 10, "sell")])
        quotes.extend([
            _quote(tick + 2, "buy", 102, 100),
            _quote(tick + 2, "sell", 1005, 1000),
            _quote(tick + 12, "sell", 1020 + pnl, 1015 + pnl),
        ])
    result = replay(signals, list(reversed(quotes)), _LIMITS, start=_START, end=_at(160), label="Fixed", delay_seconds=2)
    assert result.entries == 5 and result.open_count == 0
    assert [trade.pnl_lamports for trade in result.closed] == [100, 200, 300, 400, -100]
    assert all(trade.entry_delay_ms == 2000 and trade.reason == "source_exit" for trade in result.closed)
    assert result.fees_paid_lamports == 75
    assert result.estimated_net_pnl_lamports == result.realized_pnl_lamports == 900
    assert result.estimated_net_without_best_three_lamports == result.realized_without_best_three_lamports == 0


def test_entry_requires_on_time_signal_and_sell_route_without_lookahead() -> None:
    signals = [_signal(0, "buy", received=3), _signal(20, "sell")]
    quotes = [
        _quote(10, "buy", 102, 100),
        _quote(11, "sell", 1005, 1000),
        _quote(12, "buy", 102, 100),
        _quote(30, "sell", 1220, 1215),
    ]
    fast = replay(signals, quotes, _LIMITS, start=_START, end=_at(40), label="Fixed", delay_seconds=2)
    assert fast.entries == 0 and fast.skipped_entries == {"signal_arrived_after_target": 1}
    slower = replay(signals, quotes, _LIMITS, start=_START, end=_at(40), label="Fixed", delay_seconds=10)
    assert len(slower.closed) == 1 and slower.closed[0].entry_delay_ms == 11_000
    assert slower.closed[0].entry_quote == quotes[0].reference
    assert slower.closed[0].entry_sell_quote == quotes[1].reference
    no_entry = replay(signals, quotes[:1], _LIMITS, start=_START, end=_at(40), label="Fixed", delay_seconds=10)
    assert no_entry.entries == 0 and no_entry.skipped_entries == {"missing_entry_sell_route": 1}
    expired_buy = quotes[0].model_copy(update={"expires_at": _at(11)})
    too_late = replay(
        signals, [expired_buy, quotes[1]], _LIMITS, start=_START, end=_at(40), label="Fixed", delay_seconds=10,
    )
    assert too_late.entries == 0


def test_stop_requires_two_recent_same_size_sell_quotes_and_respects_size_caps() -> None:
    signals = [_signal(0, "buy"), _signal(0, "buy", mint=_OTHER)]
    quotes = [
        *(_quote(2, "buy", 102, 100, mint=mint) for mint in (_MINT, _OTHER)),
        *(_quote(2, "sell", 1005, 1000, mint=mint) for mint in (_MINT, _OTHER)),
        _quote(10, "sell", 705, 695), _quote(11, "sell", 705, 695, size=99),
        _quote(20, "sell", 705, 695), _quote(22, "sell", 705, 695),
    ]
    limits = Limits(10_000, 1_000, 1_020, 1_020, 1, 2_500)
    result = replay(signals, quotes, limits, start=_START, end=_at(30), label="Fixed", delay_seconds=2)
    assert result.entries == 1 and result.skipped_entries == {"size_or_capital_limit": 1}
    assert len(result.closed) == 1 and result.closed[0].reason == "confirmed_stop"
    assert result.closed[0].exit_quote == quotes[-1].reference
    assert result.realized_pnl_lamports == -320


def test_missing_mark_is_unknown_and_an_observed_no_route_is_zero_valuation() -> None:
    signals = [_signal(0, "buy")]
    quotes = [_quote(2, "buy", 102, 100), _quote(2, "sell", 1005, 1000)]
    missing = replay(signals, quotes, _LIMITS, start=_START, end=_at(30), label="Fixed", delay_seconds=2)
    assert missing.open_count == missing.unvalued_open == 1 and missing.estimated_net_pnl_lamports is None

    no_route = Quote(
        reference="no-route", mint=_MINT, side="sell", status="no_route", input_amount=100, observed_at=_at(28),
    )
    marked = replay(signals, [*quotes, no_route], _LIMITS, start=_START, end=_at(30), label="Fixed", delay_seconds=2)
    assert marked.open_count == marked.explicit_no_route == 1 and marked.unvalued_open == 0
    assert marked.estimated_net_pnl_lamports == -1010 and marked.realized_pnl_lamports == 0


def test_archive_rejects_conflicting_state_and_missing_measured_fees() -> None:
    first = _quote(2, "buy", 102, 100)
    with pytest.raises(ValidationError, match="one quote state"):
        QuoteArchive(source="synthetic", taker=_MINT, quotes=[first, first.model_copy(update={"reference": "other"})])
    data = first.model_dump()
    data["fee_lamports"] = None
    with pytest.raises(ValidationError, match="taker-paid fees"):
        Quote.model_validate(data)
