from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mi.backtest.delay import Limits, QuoteArchive, Scenario, Signal, replay
from mi.db.models import Pool, Swap, Token, Wallet, WalletActivity, WalletScore


async def _training_rank(
    session: AsyncSession, score_time: datetime, training_end_slot: int, holdout_start: datetime, maximum: int,
) -> tuple[WalletScore, list[str]]:
    anchor = (await session.scalars(
        select(WalletScore)
        .where(
            WalletScore.as_of == score_time, WalletScore.end_slot == training_end_slot,
            WalletScore.observed_at < holdout_start,
        )
        .order_by(WalletScore.observed_at.desc(), WalletScore.id.desc())
        .limit(1)
    )).one_or_none()
    if anchor is None:
        raise ValueError("No earlier score evaluation was recorded for this training cutoff")
    cohort = anchor.report.get("cohort")
    if not isinstance(cohort, list) or not all(isinstance(address, str) for address in cohort):
        raise ValueError("The earlier score cohort is unavailable")
    latest = (
        select(Wallet.address, WalletScore.score)
        .join(WalletScore, WalletScore.wallet_id == Wallet.id)
        .where(
            Wallet.address.in_(cohort), WalletScore.as_of == score_time,
            WalletScore.start_slot == anchor.start_slot, WalletScore.end_slot == training_end_slot,
            WalletScore.formula_version == anchor.formula_version, WalletScore.report["cohort"] == cohort,
            WalletScore.observed_at <= anchor.observed_at,
        )
        .distinct(Wallet.address)
        .order_by(Wallet.address, WalletScore.observed_at.desc(), WalletScore.id.desc())
        .subquery()
    )
    ranked: list[str] = list(await session.scalars(
        select(latest.c.address).where(latest.c.score.is_not(None))
        .order_by(latest.c.score.desc(), latest.c.address).limit(maximum)
    ))
    if not ranked:
        raise ValueError("The earlier cohort has no eligible scored wallets")
    return anchor, ranked


async def _holdout_signals(
    session: AsyncSession, wallets: list[str], start_slot: int, end_slot: int,
) -> list[Signal]:
    rows = await session.execute(
        select(Swap, Token.mint, WalletActivity.observed_at)
        .join(WalletActivity, WalletActivity.swap_id == Swap.id)
        .join(Pool, Pool.id == Swap.pool_id)
        .join(Token, Token.id == Pool.base_token_id)
        .where(
            Swap.wallet_address.in_(wallets), Swap.slot.between(start_slot, end_slot),
            WalletActivity.kind != "unusual",
        )
        .order_by(Swap.slot, Swap.signature, Swap.instruction_index, Swap.inner_index)
    )
    priority = {wallet: index for index, wallet in enumerate(wallets)}
    signals = []
    for swap, mint, received in rows.tuples():
        if swap.side == "buy":
            side: Literal["buy", "sell"] = "buy"
        elif swap.side == "sell":
            side = "sell"
        else:
            raise ValueError("Invalid stored swap side")
        signals.append(Signal(
            swap.wallet_address, mint, side, swap.slot, swap.signature, swap.instruction_index, swap.inner_index,
            swap.block_time, received,
        ))
    return sorted(signals, key=lambda signal: (
        signal.slot, priority[signal.wallet], signal.signature, signal.instruction_index,
        signal.inner_index if signal.inner_index is not None else -1,
    ))


def _value(amount: int | None) -> str:
    return f"{amount:,}" if amount is not None else "Unavailable"


def _results_table(scenarios: list[Scenario]) -> list[str]:
    lines = [
        "| Delay | Buy signals | Sell signals | Entries | Closed | Open | Open unvalued | Fees paid | Realized PnL | Realized PnL without best 3 | Marked net PnL | Marked net PnL without best 3 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for run in scenarios:
        lines.append(
            f"| {run.label} ({run.delay_seconds}s) | {run.buy_signals} | {run.sell_signals}"
            f" | {run.entries} | {len(run.closed)} | {run.open_count} | {run.unvalued_open}"
            f" | {_value(run.fees_paid_lamports)} | {_value(run.realized_pnl_lamports)}"
            f" | {_value(run.realized_without_best_three_lamports)} | {_value(run.estimated_net_pnl_lamports)}"
            f" | {_value(run.estimated_net_without_best_three_lamports)} |"
        )
    return lines


async def copy_delay_report(
    session: AsyncSession, archive: QuoteArchive, archive_digest: str, limits: Limits, *,
    score_time: datetime, training_end_slot: int, start_slot: int, end_slot: int,
    start: datetime, end: datetime, approval_seconds: int, top: int,
) -> str:
    if any(stamp.utcoffset() is None for stamp in (score_time, start, end)):
        raise ValueError("All experiment cutoffs must include a timezone")
    if not 0 <= training_end_slot < start_slot <= end_slot < 2**63 or not score_time < start < end:
        raise ValueError("The training period must end before the holdout in both slot and time")
    if top < 1 or not 0 < approval_seconds <= 86_400:
        raise ValueError("Expected a positive wallet count and approval delay of at most 86400 seconds")
    anchor, ranked = await _training_rank(session, score_time, training_end_slot, start, top)
    signals = await _holdout_signals(session, ranked, start_slot, end_slot)
    scenarios = [
        replay(signals, archive.quotes, limits, start=start, end=end, label=label, delay_seconds=delay)
        for label, delay in (("Fixed", 2), ("Fixed", 10), ("Fixed", 60), ("Human approval", approval_seconds))
    ]
    lines = [
        "# Copy-delay experiment",
        "",
        "Synthetic quote fixture. Results illustrate the simulator." if archive.source == "synthetic"
        else "Historical quote replay. Results are modeled at the quoted minimum output.",
        "",
        f"Training used score {anchor.formula_version} at {score_time.astimezone(UTC).isoformat()} "
        f"for slots {anchor.start_slot:,} through {training_end_slot:,}.",
        f"The holdout covers slots {start_slot:,} through {end_slot:,}, with execution times from "
        f"{start.astimezone(UTC).isoformat()} up to {end.astimezone(UTC).isoformat()}.",
        f"Quote archive source `{archive.source}` · taker `{archive.taker}` · SHA-256 `{archive_digest}`.",
        "",
        "## Ranked training sample",
        "",
        "| Rank | Wallet | Holdout buy signals | Holdout sell signals |",
        "|---:|---|---:|---:|",
    ]
    for rank, wallet in enumerate(ranked, 1):
        buys = sum(signal.wallet == wallet and signal.side == "buy" for signal in signals)
        sells = sum(signal.wallet == wallet and signal.side == "sell" for signal in signals)
        lines.append(f"| {rank} | `{wallet}` | {buys} | {sells} |")
    lines.extend([
        "", "## Simulated results in lamports", "",
        *_results_table(scenarios), "",
        "Marked net PnL includes executable liquidation marks for open positions at the cutoff. "
        "A recorded no-route observation values the position at zero. Missing or stale marks make net PnL unavailable. "
        "The best-three sensitivity subtracts the three largest positive closed trades. A small or "
        "incomplete sample can leave profitability unresolved.", "",
        "## Coverage and execution assumptions", "",
        f"Starting capital {limits.capital_lamports:,} lamports. Fixed input {limits.trade_lamports:,} lamports. "
        f"Position cap {limits.position_cap_lamports:,}, exposure cap {limits.exposure_cap_lamports:,}, "
        f"and up to {limits.max_open_positions} open positions.",
        f"Entry and exit slippage caps {limits.entry_slippage_bps} and {limits.exit_slippage_bps} bps. "
        f"Fixed stop {Decimal(limits.stop_bps) / 100}% confirmed by two fresh sell quotes. "
        "The first source sell requests a full exit. A late sell signal can request an exit when received.",
        "Delays are measured from source block time. Buys arriving after the target are skipped. "
        "The replay looks for a size-matched buy quote within five seconds of the target and requires a fresh "
        "sell quote for the resulting amount. Taker-paid lamport fees are subtracted separately.",
        "",
    ])
    for run in scenarios:
        reasons = ", ".join(f"{key.replace('_', ' ')} ({count})" for key, count in run.skipped_entries.items()) or "none"
        lines.append(
            f"- **{run.label} {run.delay_seconds}s** — skipped entries {reasons}. Late sell signals "
            f"{run.late_exit_signals}. Open positions with explicit no route {run.explicit_no_route}."
        )
    if any(run.closed for run in scenarios):
        lines.extend([
            "", "## Closed copy evidence", "",
            "| Scenario | Source buy | Entry quote | Sell-route check | Exit quote | Entry delay (ms) | Exit reason | PnL (lamports) |",
            "|---|---|---|---|---|---:|---|---:|",
        ])
        for run in scenarios:
            for trade in run.closed:
                lines.append(
                    f"| {run.label} {run.delay_seconds}s | `{trade.entry_signal}` | `{trade.entry_quote}`"
                    f" | `{trade.entry_sell_quote}` | `{trade.exit_quote}` | {trade.entry_delay_ms}"
                    f" | {trade.reason.replace('_', ' ')}"
                    f" | {_value(trade.pnl_lamports)} |"
                )
    return "\n".join(lines)
