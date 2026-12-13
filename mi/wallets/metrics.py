"""Point-in-time research metrics and versioned wallet quality scores."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from statistics import median

from mi.wallets.accounting import ClosedTrade, NetworkExpense, TokenBurn, WalletLedger

FORMULA_VERSION = "v1"
_MIN_TRADES = 50
_MIN_ACTIVE_DAYS = 30
_PRIOR_TRADES = 20
_DAY = 86_400
_RECENT = 30 * _DAY
_ZERO = Decimal(0)
_ONE = Decimal(1)


@dataclass(frozen=True, slots=True)
class _Trade:
    timestamp: int | None
    cost: int
    pnl: int
    holding_seconds: int | None


@dataclass(slots=True)
class _Sample:
    metrics: dict[str, object]
    reasons: list[str]
    flags: list[str]
    weighted_return: Decimal
    win_rate: Decimal
    factor_component: Decimal
    consistency: Decimal
    drawdown_component: Decimal
    count: int


@dataclass(frozen=True, slots=True)
class WalletScoreResult:
    metrics: dict[str, object]
    score: Decimal | None
    components: dict[str, Decimal | None]
    reasons: list[str]
    flags: list[str]
    prior: dict[str, Decimal] | None


def _closed_trade(event: ClosedTrade) -> _Trade | None:
    if not event.lots or any(lot.cost_lamports is None or lot.pnl_lamports is None for lot in event.lots):
        return None
    total_units = sum(lot.amount for lot in event.lots)
    holding = (
        sum(lot.amount * lot.held_seconds for lot in event.lots if lot.held_seconds is not None) // total_units
        if all(lot.held_seconds is not None for lot in event.lots) else None
    )
    return _Trade(
        event.timestamp,
        sum(lot.cost_lamports for lot in event.lots if lot.cost_lamports is not None),
        sum(lot.pnl_lamports for lot in event.lots if lot.pnl_lamports is not None),
        holding,
    )


def _drawdown(cashflows: list[int]) -> int:
    equity = peak = drawdown = 0
    for cashflow in cashflows:
        equity += cashflow
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return drawdown


def _week(timestamp: int) -> int:
    # 1970-01-01 was a Thursday. Align buckets to Monday UTC.
    return (timestamp // _DAY + 3) // 7


def _sample(ledger: WalletLedger, as_of: int) -> _Sample:
    trade_activity = ledger.trade_activity
    if ledger.latest_transaction_at is not None and ledger.latest_transaction_at > as_of:
        raise ValueError("Score timestamp precedes a transaction in the selected history window")
    reasons = []
    if not ledger.reconciled_in_window:
        reasons.append("Accounting evidence is uncertain")
    if ledger.missing_transaction_time:
        reasons.append("Transaction timestamps are incomplete")

    events: list[_Trade | NetworkExpense | TokenBurn] = []
    cashflows: list[int] = []
    trades: list[_Trade] = []
    unpriced = 0
    for observation in ledger.performance:
        if isinstance(observation, NetworkExpense):
            events.append(observation)
            cashflows.append(-observation.lamports)
        elif isinstance(observation, TokenBurn):
            if observation.cost_lamports is not None:
                events.append(observation)
                cashflows.append(-observation.cost_lamports)
        elif (trade := _closed_trade(observation)) is not None:
            trades.append(trade)
            events.append(trade)
            cashflows.append(trade.pnl)
        else:
            unpriced += 1

    count = len(trades)
    active_days = len({timestamp // _DAY for timestamp in trade_activity})
    win_rate = Decimal(sum(trade.pnl > 0 for trade in trades)) / count if count else _ZERO
    raw_returns = [Decimal(trade.pnl) / trade.cost for trade in trades if trade.cost > 0]
    holdings = [Decimal(trade.holding_seconds) for trade in trades if trade.holding_seconds is not None]
    gains = sum(value for value in cashflows if value > 0)
    losses = -sum(value for value in cashflows if value < 0)
    capital = sum(trade.cost for trade in trades)
    if len(raw_returns) != count:
        reasons.append("One or more closed trades have zero measured cost")
    if count < _MIN_TRADES:
        reasons.append("Fewer than 50 priced closed trades")
    if active_days < _MIN_ACTIVE_DAYS:
        reasons.append("Fewer than 30 active UTC days")
    if unpriced:
        reasons.append("One or more closed trades have unknown PnL")

    last_activity = max(trade_activity, default=None)
    flags = []
    if last_activity is None or as_of - last_activity > _RECENT:
        flags.append("inactive")
        reasons.append("No verified trade activity in the last 30 days")
    recent_trades = [trade for trade in trades if trade.timestamp is not None and trade.timestamp >= as_of - _RECENT]
    recent_pnl = sum(
        cashflow for event, cashflow in zip(events, cashflows, strict=True)
        if event.timestamp is not None and event.timestamp >= as_of - _RECENT
    )
    if recent_trades and recent_pnl <= 0 < sum(cashflows) - recent_pnl:
        flags.append("recent_underperformance")

    wins = sorted((trade.pnl for trade in trades if trade.pnl > 0), reverse=True)
    gain_cap = wins[3] if len(wins) > 3 else 0
    weighted_capital = weighted_pnl = 0
    adjusted_gains = adjusted_losses = 0
    adjusted: list[int] = []
    weeks: dict[int, int] = defaultdict(int)
    raw_weeks: dict[int, int] = defaultdict(int)
    for event, cashflow in zip(events, cashflows, strict=True):
        pnl = min(cashflow, gain_cap) if isinstance(event, _Trade) else cashflow
        multiplier = 2 if event.timestamp is not None and event.timestamp >= as_of - _RECENT else 1
        if isinstance(event, _Trade):
            weighted_capital += event.cost * multiplier
        weighted_pnl += pnl * multiplier
        adjusted_gains += max(0, pnl) * multiplier
        adjusted_losses += max(0, -pnl) * multiplier
        adjusted.append(pnl)
        if event.timestamp is not None:
            weeks[_week(event.timestamp)] += pnl
            raw_weeks[_week(event.timestamp)] += cashflow
    elapsed_weeks = _week(as_of) - min(weeks) + 1 if weeks else 0
    positive_weeks = sum(value > 0 for value in weeks.values())
    consistency = Decimal(positive_weeks) / elapsed_weeks if elapsed_weeks else _ZERO
    if adjusted_losses:
        factor_component = min(_ONE, Decimal(adjusted_gains) / (adjusted_losses * 2))
    else:
        factor_component = _ONE if adjusted_gains else _ZERO
    drawdown_component = max(_ZERO, _ONE - Decimal(_drawdown(adjusted)) / capital) if capital else _ZERO
    weighted_return = Decimal(weighted_pnl) / weighted_capital if weighted_capital else _ZERO

    metrics: dict[str, object] = {
        "priced_closed_trades": count,
        "unpriced_closed_trades": unpriced,
        "active_utc_days": active_days,
        "closed_trades_per_active_day": Decimal(count) / active_days if active_days else None,
        "net_realized_known_pnl_lamports": sum(cashflows) if events else None,
        "net_pnl_without_best_three_lamports": sum(cashflows) - sum(wins[:3]) if events else None,
        "unallocated_network_fees_lamports": ledger.unallocated_network_fees_lamports,
        "win_rate": win_rate if count else None,
        "profit_factor_after_unallocated_fees": Decimal(gains) / losses if losses else None,
        "no_losses_observed": gains > 0 and losses == 0,
        "realized_drawdown_lamports": _drawdown(cashflows) if events else None,
        "mean_trade_return": sum(raw_returns, _ZERO) / len(raw_returns) if raw_returns else None,
        "median_trade_return": median(raw_returns) if raw_returns else None,
        "median_holding_seconds": median(holdings) if holdings else None,
        "weekly_realized_pnl_lamports": dict(sorted(raw_weeks.items())),
        "observed_weeks_including_inactive": elapsed_weeks,
        "profitable_week_fraction": (
            Decimal(sum(value > 0 for value in raw_weeks.values())) / elapsed_weeks if elapsed_weeks else None
        ),
        "recent_net_realized_pnl_lamports": recent_pnl if recent_trades or recent_pnl else None,
        "last_trade_unix_time": last_activity,
        "copyability": None,
        "achievable_latency_seconds": None,
    }
    return _Sample(metrics, reasons, flags, weighted_return, win_rate, factor_component, consistency,
                   drawdown_component, count)


def evaluate_wallets(ledgers: dict[str, WalletLedger], as_of: datetime) -> dict[str, WalletScoreResult]:
    if as_of.utcoffset() is None:
        raise ValueError("Score timestamp requires a timezone")
    at = as_of.astimezone(UTC)
    delta = at - datetime(1970, 1, 1, tzinfo=UTC)
    timestamp = delta // timedelta(seconds=1)
    with localcontext(prec=40):
        samples = {address: _sample(ledger, timestamp) for address, ledger in sorted(ledgers.items())}
        eligible = [sample for sample in samples.values() if not sample.reasons]
        return_sum = sum((sample.weighted_return for sample in eligible), _ZERO)
        win_sum = sum((sample.win_rate for sample in eligible), _ZERO)
        results = {}
        for address, sample in samples.items():
            if sample.reasons:
                results[address] = WalletScoreResult(sample.metrics, None, {}, sample.reasons, sample.flags, None)
                continue
            peers = len(eligible) - 1
            average_return = (return_sum - sample.weighted_return) / peers if peers else _ZERO
            average_win_rate = (win_sum - sample.win_rate) / peers if peers else Decimal("0.5")
            adjusted_return = (
                sample.weighted_return * sample.count + average_return * _PRIOR_TRADES
            ) / (sample.count + _PRIOR_TRADES)
            adjusted_win_rate = (
                sample.win_rate * sample.count + average_win_rate * _PRIOR_TRADES
            ) / (sample.count + _PRIOR_TRADES)
            components: dict[str, Decimal | None] = {
                "profitability": 25 * min(_ONE, max(_ZERO, adjusted_return / Decimal("0.10"))),
                "consistency": 20 * sample.consistency,
                "drawdown": 20 * sample.drawdown_component,
                "win_rate_and_profit_factor": 15 * (adjusted_win_rate + sample.factor_component) / 2,
                "sample_size": 10 * min(_ONE, Decimal(sample.count) / 200),
                "copyability": None,
            }
            score = sum((points for points in components.values() if points is not None), _ZERO).quantize(
                Decimal("0.01"),
            )
            results[address] = WalletScoreResult(
                sample.metrics, score, components, [], sample.flags,
                {"peer_mean_capped_return": average_return, "peer_mean_win_rate": average_win_rate},
            )
        return results
