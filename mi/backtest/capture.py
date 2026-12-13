"""Bounded, read-only capture of Jupiter quote evidence for delayed-copy replay."""

import argparse
import asyncio
import json
import logging
import os
import re
from collections import deque
from datetime import UTC, datetime
from itertools import cycle
from pathlib import Path
from typing import TextIO
from uuid import uuid4

import httpx

from mi.backtest.delay import FeeCharge, Quote, QuoteArchive, Side
from mi.core.config import Settings
from mi.core.logging import redact_logs
from mi.decode.pump_layouts import WRAPPED_SOL
from mi.providers.jupiter import MAX_AMOUNT, JupiterError, JupiterMarket, raw_amount

_LOG = logging.getLogger("mi.backtest.capture")
_ADDRESS = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")


def _flush(capture: TextIO) -> None:
    capture.flush()
    os.fsync(capture.fileno())


async def capture_quotes(
    market: JupiterMarket,
    output: Path,
    *,
    mints: list[str],
    taker: str,
    trade_lamports: int,
    request_budget: int,
    prior_sizes: dict[str, list[int]],
) -> None:
    if not _ADDRESS.fullmatch(taker):
        raise ValueError("Expected a Solana taker public address")
    if not mints or any(not _ADDRESS.fullmatch(mint) or mint == WRAPPED_SOL for mint in mints):
        raise ValueError("Expected at least one non-SOL token mint")
    if request_budget <= 0 or not 0 < trade_lamports <= MAX_AMOUNT:
        raise ValueError("The request budget and trade size must be positive")
    if any(mint not in mints or any(not 0 < size <= MAX_AMOUNT for size in sizes)
           for mint, sizes in prior_sizes.items()):
        raise ValueError("Each prior sell size must be positive and match a selected mint")
    if output.suffix != ".jsonl":
        raise ValueError("Choose a new output path ending in .jsonl")

    selected = list(dict.fromkeys(mints))
    sizes = {mint: deque(dict.fromkeys(prior_sizes.get(mint, ()))) for mint in selected}
    known = {mint: set(queue) for mint, queue in sizes.items()}
    seen_ids: set[str] = set()
    spent = 0
    with output.open("x", encoding="utf-8") as capture:
        header = QuoteArchive(source="jupiter-swap-v2", taker=taker, quotes=[])
        capture.write(header.model_dump_json(exclude={"quotes"}) + "\n")
        _flush(capture)

        async def observe(mint: str, side: Side, amount: int) -> Quote:
            nonlocal spent
            spent += 1
            input_mint, output_mint = (WRAPPED_SOL, mint) if side == "buy" else (mint, WRAPPED_SOL)
            try:
                evidence = await market.archive_order(input_mint, output_mint, amount, taker)
                when = datetime.now(UTC)
                if evidence.request_id in seen_ids:
                    raise JupiterError("Jupiter repeated a quote request ID")
                seen_ids.add(evidence.request_id)
                if evidence.expires_at is not None and evidence.expires_at <= when:
                    raise JupiterError("Jupiter quote expired before capture")
                fees = sum(charge.lamports for charge in evidence.charges if charge.payer == taker)
                if fees > MAX_AMOUNT:
                    raise JupiterError("Jupiter taker fees exceed the amount range")
                row = Quote(
                    reference=evidence.request_id, mint=mint, side=side, observed_at=when,
                    input_amount=amount, status="buildable", out_amount=evidence.out_amount,
                    min_out_amount=evidence.min_out_amount, fee_lamports=fees, expires_at=evidence.expires_at,
                    fee_charges=tuple(FeeCharge(
                        kind=charge.kind, lamports=charge.lamports, payer=charge.payer,
                    ) for charge in evidence.charges),
                )
            except JupiterError as error:
                _LOG.warning("Quote unavailable for %s %s %d. %s", side, mint, amount, error)
                row = Quote(
                    reference=f"unavailable-{uuid4()}", mint=mint, side=side, observed_at=datetime.now(UTC),
                    input_amount=amount, status="unavailable",
                )
            capture.write(row.model_dump_json(exclude_none=True) + "\n")
            _flush(capture)
            return row

        for mint in cycle(selected):
            if spent >= request_budget:
                break
            buy = await observe(mint, "buy", trade_lamports)
            paired = buy.min_out_amount
            if paired is not None:
                if paired not in known[mint]:
                    known[mint].add(paired)
                    sizes[mint].append(paired)
                if spent < request_budget:
                    await observe(mint, "sell", paired)
            if spent >= request_budget or not sizes[mint]:
                continue
            if sizes[mint][0] == paired:
                sizes[mint].rotate(-1)
            additional = sizes[mint][0]
            sizes[mint].rotate(-1)
            if additional != paired:
                await observe(mint, "sell", additional)


async def _run(settings: Settings, args: argparse.Namespace) -> None:
    if settings.jupiter_api_key is None:
        raise ValueError("JUPITER_API_KEY must be configured on the cloud host")
    prior_sizes: dict[str, list[int]] = {}
    for entry in args.sell_size:
        mint, _, raw = entry.partition(":")
        amount = raw_amount(raw)
        prior_sizes.setdefault(mint, []).append(amount)
    async with httpx.AsyncClient() as http:
        await capture_quotes(
            JupiterMarket(http, settings.jupiter_api_key), args.output,
            mints=args.mint, taker=args.taker, trade_lamports=args.trade_lamports,
            request_budget=args.request_budget, prior_sizes=prior_sizes,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture a bounded Jupiter quote archive for cloud replay")
    parser.add_argument("--mint", required=True, action="append")
    parser.add_argument("--taker", required=True)
    parser.add_argument("--trade-lamports", required=True, type=int)
    parser.add_argument("--request-budget", required=True, type=int)
    parser.add_argument("--sell-size", action="append", default=[], metavar="MINT:RAW_AMOUNT")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    try:
        settings = Settings.from_env()
    except ValueError as error:
        _LOG.error("%s", error)
        raise SystemExit(1) from None
    with redact_logs(settings.secret_values()):
        try:
            asyncio.run(_run(settings, args))
        except (OSError, ValueError) as error:
            _LOG.error("%s", error)
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
