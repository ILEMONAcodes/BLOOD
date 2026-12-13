"""Read-only replay of delayed wallet signals against archived exact-size quotes."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import groupby
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from mi.decode.pump_layouts import WRAPPED_SOL

Side = Literal["buy", "sell"]
_QUOTE_WINDOW = timedelta(seconds=5)
_ADDRESS = r"^[1-9A-HJ-NP-Za-km-z]{32,44}$"
_U64 = 2**64 - 1


class FeeCharge(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    kind: Literal["signature", "priority", "rent"]
    lamports: int = Field(ge=0, le=_U64)
    payer: str | None = Field(default=None, pattern=_ADDRESS)

    @model_validator(mode="after")
    def check_payer(self) -> "FeeCharge":
        if self.lamports and self.payer is None:
            raise ValueError("Nonzero fees need a known payer")
        return self


class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    reference: str = Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9._:-]+$")
    mint: str = Field(pattern=_ADDRESS)
    side: Side
    observed_at: AwareDatetime
    input_amount: int = Field(gt=0, le=_U64)
    status: Literal["buildable", "no_route", "unavailable"]
    out_amount: int | None = Field(default=None, gt=0, le=_U64)
    min_out_amount: int | None = Field(default=None, gt=0, le=_U64)
    fee_lamports: int | None = Field(default=None, ge=0, le=_U64)
    expires_at: AwareDatetime | None = None
    fee_charges: tuple[FeeCharge, ...] | None = None

    @model_validator(mode="after")
    def check_evidence(self) -> "Quote":
        if self.mint == WRAPPED_SOL:
            raise ValueError("Expected a token mint other than wrapped SOL")
        if self.status == "buildable":
            if (
                self.out_amount is None or self.min_out_amount is None or self.fee_lamports is None
                or self.min_out_amount > self.out_amount
                or (self.expires_at is not None and self.expires_at <= self.observed_at)
            ):
                raise ValueError("Buildable quotes need valid output amounts and taker-paid fees")
        elif any(
            value is not None
            for value in (self.out_amount, self.min_out_amount, self.fee_lamports, self.expires_at, self.fee_charges)
        ):
            raise ValueError("Unavailable routes cannot carry executable amounts or fees")
        return self


class QuoteArchive(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    source: Literal["jupiter-swap-v2", "synthetic"]
    taker: str = Field(pattern=_ADDRESS)
    quotes: list[Quote]

    @model_validator(mode="after")
    def unique_quotes(self) -> "QuoteArchive":
        if len({quote.reference for quote in self.quotes}) != len(self.quotes):
            raise ValueError("Quote references must be unique")
        keys = {(quote.mint, quote.side, quote.input_amount, quote.observed_at) for quote in self.quotes}
        if len(keys) != len(self.quotes):
            raise ValueError("Only one quote state is allowed per time, mint, direction, and size")
        for quote in self.quotes:
            if quote.fee_charges is None:
                continue
            if (
                len(quote.fee_charges) != 3
                or {charge.kind for charge in quote.fee_charges} != {"signature", "priority", "rent"}
                or sum(charge.lamports for charge in quote.fee_charges if charge.payer == self.taker) != quote.fee_lamports
            ):
                raise ValueError("The taker fee must match the archived signature, priority and rent charges")
        return self


@dataclass(frozen=True, slots=True)
class Signal:
    wallet: str
    mint: str
    side: Side
    slot: int
    signature: str
    instruction_index: int
    inner_index: int | None
    traded_at: datetime | None
    received_at: datetime


@dataclass(frozen=True, slots=True)
class Limits:
    capital_lamports: int
    trade_lamports: int
    position_cap_lamports: int
    exposure_cap_lamports: int
    max_open_positions: int
    stop_bps: int
    entry_slippage_bps: int = 300
    exit_slippage_bps: int = 1000

    def __post_init__(self) -> None:
        if not 0 < self.trade_lamports <= self.position_cap_lamports <= self.exposure_cap_lamports <= self.capital_lamports:
            raise ValueError("Expected positive trade size, position cap, exposure cap, and capital in ascending order")
        if self.max_open_positions <= 0 or not 0 < self.stop_bps < 10_000:
            raise ValueError("Expected a positive position limit and a stop between 1 and 9999 bps")
        if not 0 <= self.entry_slippage_bps <= 10_000 or not 0 <= self.exit_slippage_bps <= 10_000:
            raise ValueError("Slippage limits must be between 0 and 10000 bps")


@dataclass(frozen=True, slots=True)
class _Entry:
    signal: Signal
    not_before: datetime
    deadline: datetime
    blocked: str = "missing_buy_quote"


@dataclass(slots=True)
class _Position:
    entry: _Entry
    quote: Quote
    entry_sell_quote: Quote
    amount: int
    cost: int
    entered_at: datetime
    stop_seen_at: datetime | None = None
    exit_reason: str | None = None


@dataclass(frozen=True, slots=True)
class ClosedTrade:
    wallet: str
    mint: str
    entry_signal: str
    entry_quote: str
    entry_sell_quote: str
    exit_quote: str
    entry_delay_ms: int
    reason: str
    pnl_lamports: int


@dataclass(frozen=True, slots=True)
class Scenario:
    label: str
    delay_seconds: int
    buy_signals: int
    sell_signals: int
    entries: int
    closed: list[ClosedTrade]
    open_count: int
    unvalued_open: int
    explicit_no_route: int
    fees_paid_lamports: int
    realized_pnl_lamports: int
    realized_without_best_three_lamports: int
    estimated_net_pnl_lamports: int | None
    estimated_net_without_best_three_lamports: int | None
    skipped_entries: dict[str, int]
    late_exit_signals: int


def _usable(quote: Quote, max_slippage: int) -> bool:
    return (
        quote.status == "buildable" and quote.min_out_amount is not None and quote.out_amount is not None
        and (quote.out_amount - quote.min_out_amount) * 10_000 <= quote.out_amount * max_slippage
    )


def _current(quote: Quote, at: datetime) -> bool:
    return (
        timedelta(0) <= at - quote.observed_at <= _QUOTE_WINDOW
        and (quote.expires_at is None or at < quote.expires_at)
    )


@dataclass(slots=True)
class _Replay:
    limits: Limits
    cash: int
    pending: dict[str, _Entry] = field(default_factory=dict)
    positions: dict[str, _Position] = field(default_factory=dict)
    latest_sell: dict[tuple[str, int], Quote] = field(default_factory=dict)
    latest_buy: dict[str, Quote] = field(default_factory=dict)
    closed: list[ClosedTrade] = field(default_factory=list)
    skipped: Counter[str] = field(default_factory=Counter)
    buys: int = 0
    sells: int = 0
    late_exits: int = 0
    fees: int = 0
    entries: int = 0

    def expire(self, at: datetime) -> None:
        for mint, request in list(self.pending.items()):
            if request.deadline < at:
                del self.pending[mint]
                self.skipped[request.blocked] += 1

    def signal(self, signal: Signal, at: datetime, end: datetime) -> None:
        position = self.positions.get(signal.mint)
        if signal.side == "sell":
            if position is not None and position.entry.signal.wallet == signal.wallet:
                position.exit_reason = position.exit_reason or "source_exit"
            pending = self.pending.get(signal.mint)
            if pending is not None and pending.signal.wallet == signal.wallet:
                del self.pending[signal.mint]
                self.skipped["source_exited_before_entry"] += 1
            return
        if position is not None or signal.mint in self.pending:
            self.skipped["already_open_or_pending"] += 1
            return
        self.pending[signal.mint] = _Entry(signal, at, min(at + _QUOTE_WINDOW, end))

    def buy(self, quote: Quote) -> None:
        if quote.input_amount != self.limits.trade_lamports:
            return
        self.latest_buy[quote.mint] = quote
        self._try_buy(quote.mint, quote.observed_at)

    def _try_buy(self, mint: str, at: datetime) -> None:
        pending = self.pending.get(mint)
        quote = self.latest_buy.get(mint)
        if pending is None or quote is None or quote.observed_at < pending.not_before or not _current(quote, at):
            return
        if not _usable(quote, self.limits.entry_slippage_bps):
            self.pending[mint] = _Entry(pending.signal, pending.not_before, pending.deadline, "unusable_buy_quote")
            return
        assert quote.min_out_amount is not None and quote.fee_lamports is not None
        route = self.latest_sell.get((quote.mint, quote.min_out_amount))
        if (
            route is None or not _current(route, at) or not _usable(route, self.limits.exit_slippage_bps)
            or route.fee_lamports is None or route.min_out_amount is None or route.fee_lamports >= route.min_out_amount
        ):
            self.pending[mint] = _Entry(pending.signal, pending.not_before, pending.deadline, "missing_entry_sell_route")
            return
        cost = quote.input_amount + quote.fee_lamports
        if (
            cost > min(self.cash, self.limits.position_cap_lamports)
            or len(self.positions) >= self.limits.max_open_positions
            or cost + sum(position.cost for position in self.positions.values()) > self.limits.exposure_cap_lamports
        ):
            del self.pending[mint]
            self.skipped["size_or_capital_limit"] += 1
            return
        self.cash -= cost
        self.fees += quote.fee_lamports
        self.entries += 1
        self.positions[mint] = _Position(pending, quote, route, quote.min_out_amount, cost, at)
        del self.pending[mint]

    def sell(self, quote: Quote) -> None:
        self.latest_sell[quote.mint, quote.input_amount] = quote
        position = self.positions.get(quote.mint)
        if position is None:
            self._try_buy(quote.mint, quote.observed_at)
            return
        if position.amount != quote.input_amount:
            return
        if not _usable(quote, self.limits.exit_slippage_bps):
            position.stop_seen_at = None
            if quote.status == "no_route":
                position.exit_reason = position.exit_reason or "route_loss"
            return
        assert quote.min_out_amount is not None and quote.fee_lamports is not None
        net = quote.min_out_amount - quote.fee_lamports
        at = quote.observed_at
        if net * 10_000 <= position.cost * (10_000 - self.limits.stop_bps):
            if (
                position.stop_seen_at is not None
                and timedelta(0) < at - position.stop_seen_at <= _QUOTE_WINDOW
            ):
                position.exit_reason = position.exit_reason or "confirmed_stop"
            position.stop_seen_at = at
        else:
            position.stop_seen_at = None
        if position.exit_reason is None or self.cash < quote.fee_lamports:
            return
        signal = position.entry.signal
        assert signal.traded_at is not None
        self.closed.append(ClosedTrade(
            signal.wallet, signal.mint, signal.signature, position.quote.reference,
            position.entry_sell_quote.reference, quote.reference,
            (position.entered_at - signal.traded_at) // timedelta(milliseconds=1),
            position.exit_reason, net - position.cost,
        ))
        self.cash += net
        self.fees += quote.fee_lamports
        del self.positions[quote.mint]

    def finish(self, label: str, delay: int, end: datetime) -> Scenario:
        self.expire(end + timedelta(microseconds=1))
        unvalued = no_route = liquidation = 0
        for mint, position in self.positions.items():
            quote = self.latest_sell.get((mint, position.amount))
            if quote is not None and _current(quote, end) and quote.status == "no_route":
                no_route += 1
                continue
            if (
                quote is None or not _current(quote, end)
                or not _usable(quote, self.limits.exit_slippage_bps)
                or quote.min_out_amount is None or quote.fee_lamports is None
                or quote.fee_lamports > self.cash
            ):
                unvalued += 1
                continue
            liquidation += max(0, quote.min_out_amount - quote.fee_lamports)
        realized = sum(trade.pnl_lamports for trade in self.closed)
        best = sum(sorted((trade.pnl_lamports for trade in self.closed if trade.pnl_lamports > 0), reverse=True)[:3])
        equity_pnl = self.cash + liquidation - self.limits.capital_lamports if not unvalued else None
        return Scenario(
            label, delay, self.buys, self.sells, self.entries, self.closed,
            len(self.positions), unvalued, no_route, self.fees, realized, realized - best,
            equity_pnl, equity_pnl - best if equity_pnl is not None else None, dict(sorted(self.skipped.items())),
            self.late_exits,
        )


def replay(
    signals: list[Signal], quotes: list[Quote], limits: Limits, *,
    start: datetime, end: datetime, label: str, delay_seconds: int,
) -> Scenario:
    if start.utcoffset() is None or end.utcoffset() is None or start >= end or delay_seconds <= 0:
        raise ValueError("Expected an increasing timezone-aware window and a positive delay")
    game = _Replay(limits, limits.capital_lamports)
    timeline: list[tuple[datetime, int, Signal | Quote]] = []
    for signal in signals:
        if signal.side == "buy":
            game.buys += 1
        else:
            game.sells += 1
        if signal.traded_at is None or not start <= signal.traded_at < end:
            if signal.side == "buy":
                game.skipped["missing_or_outside_signal_time"] += 1
            continue
        due = signal.traded_at + timedelta(seconds=delay_seconds)
        if signal.side == "buy" and signal.received_at > due:
            game.skipped["signal_arrived_after_target"] += 1
            continue
        if signal.side == "sell" and signal.received_at > due:
            game.late_exits += 1
        at = max(due, signal.received_at)
        if at >= end:
            if signal.side == "buy":
                game.skipped["target_outside_window"] += 1
            continue
        timeline.append((at, 0 if signal.side == "sell" else 1, signal))
    ordered_quotes = sorted(quotes, key=lambda quote: (quote.mint, quote.input_amount, quote.reference))
    timeline.extend(
        (quote.observed_at, 2 if quote.side == "sell" else 3, quote)
        for quote in ordered_quotes if start <= quote.observed_at < end
    )
    timeline.sort(key=lambda event: (event[0], event[1]))
    for at, events in groupby(timeline, key=lambda event: event[0]):
        game.expire(at)
        simultaneous = list(events)
        exits = {
            (value.wallet, value.mint)
            for _, _, value in simultaneous if isinstance(value, Signal) and value.side == "sell"
        }
        for _, _, value in simultaneous:
            if isinstance(value, Signal):
                if value.side == "buy" and (value.wallet, value.mint) in exits:
                    game.skipped["source_exited_before_entry"] += 1
                else:
                    game.signal(value, at, end)
            elif value.side == "sell":
                game.sell(value)
            else:
                game.buy(value)
    return game.finish(label, delay_seconds, end)
