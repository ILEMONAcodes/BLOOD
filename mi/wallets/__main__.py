import argparse
import asyncio
import json
import logging
import re
from dataclasses import replace
from datetime import datetime
from urllib.parse import urlsplit

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mi.core.config import Settings
from mi.core.logging import redact_logs
from mi.db.connection import database_url
from mi.providers.helius import HeliusClient
from mi.wallets.backfill import backfill_wallet
from mi.wallets.cluster_report import record_wallet_clusters
from mi.wallets.discovery import discover_in_pool, record_leaderboard_candidate
from mi.wallets.report import reconstruct_wallet
from mi.wallets.scoring import record_wallet_scores

_LOG = logging.getLogger("mi.wallets")
_ADDRESS = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")


def address(value: str) -> str:
    if not _ADDRESS.fullmatch(value):
        raise argparse.ArgumentTypeError("Expected a Solana address")
    return value


def public_url(value: str) -> str:
    try:
        url = urlsplit(value)
        if url.scheme == "https" and url.hostname and url.username is None and url.password is None:
            return value
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Expected a public HTTPS source URL")


async def run(settings: Settings, args: argparse.Namespace) -> bool:
    engine = create_async_engine(database_url(settings), hide_parameters=True)
    sessions = async_sessionmaker(engine)
    try:
        if args.command == "add-leaderboard":
            async with sessions.begin() as session:
                added = await record_leaderboard_candidate(session, args.wallet, args.source_url)
            _LOG.info("New unverified leaderboard sources recorded: %d", added)
            return True

        if args.command == "positions":
            async with sessions() as session:
                report = await reconstruct_wallet(session, args.wallet, args.from_slot, args.through_slot)
            print(json.dumps(report, indent=2))
            return True

        if args.command == "score":
            async with sessions.begin() as session:
                report = await record_wallet_scores(session, args.wallet, args.from_slot, args.through_slot, args.as_of)
            print(json.dumps(report, indent=2))
            return True

        if args.command == "cluster":
            async with sessions.begin() as session:
                report = await record_wallet_clusters(
                    session, set(args.wallet), args.from_slot, args.through_slot,
                    service_addresses=set(args.exclude_service), reviewed_funders=set(args.non_service_funder),
                )
            print(json.dumps(report, indent=2))
            return report["confirmations"] is not None

        async with httpx.AsyncClient() as http:
            if args.command == "backfill":
                effective_budget = min(args.max_credits, settings.helius_rpc_credit_budget)
                budgeted = replace(settings, helius_rpc_credit_budget=effective_budget)
                result = await backfill_wallet(
                    sessions, HeliusClient(http, budgeted), address=args.wallet,
                    start_slot=args.from_slot, end_slot=args.through_slot,
                )
                _LOG.info(
                    "Wallet history %s for slots %d through %d. Estimated RPC credits used %d of %d.",
                    result.status, args.from_slot, args.through_slot, result.estimated_credits, effective_budget,
                )
                if result.reason is not None:
                    _LOG.info("%s", result.reason)
                return result.status == "complete"
            count, incomplete = await discover_in_pool(
                sessions, HeliusClient(http, settings), mint=args.mint, pool=args.pool, limit=args.limit,
            )
        _LOG.info("New on-chain sources: %d. Transactions with incomplete evidence: %d", count, incomplete)
        return incomplete == 0
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Discover Solana wallets and collect their finalized history")
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan", help="Scan recent finalized signatures for a tracked token pool")
    scan.add_argument("--mint", required=True, type=address)
    scan.add_argument("--pool", required=True, type=address)
    scan.add_argument("--limit", type=int, default=20, help="Maximum recent signatures to request (default 20)")
    leaderboard = commands.add_parser("add-leaderboard", help="Save an unverified public leaderboard lead")
    leaderboard.add_argument("--wallet", required=True, type=address)
    leaderboard.add_argument("--source-url", required=True, type=public_url)
    backfill = commands.add_parser("backfill", help="Collect or resume a wallet's finalized history")
    backfill.add_argument("--wallet", required=True, type=address)
    backfill.add_argument("--from-slot", required=True, type=int)
    backfill.add_argument("--through-slot", required=True, type=int)
    backfill.add_argument("--max-credits", required=True, type=int, help="Maximum estimated RPC credits for this run")
    positions = commands.add_parser("positions", help="Reconstruct FIFO lots and PnL for a complete backfill")
    positions.add_argument("--wallet", required=True, type=address)
    positions.add_argument("--from-slot", required=True, type=int)
    positions.add_argument("--through-slot", required=True, type=int)
    score = commands.add_parser("score", help="Store and display versioned wallet scores for research")
    score.add_argument("--wallet", required=True, action="append", type=address)
    score.add_argument("--from-slot", required=True, type=int)
    score.add_argument("--through-slot", required=True, type=int)
    score.add_argument("--as-of", required=True, type=datetime.fromisoformat)
    cluster = commands.add_parser("cluster", help="Store wallet clusters and their on-chain evidence for research")
    cluster.add_argument("--wallet", required=True, action="append", type=address)
    cluster.add_argument("--from-slot", required=True, type=int)
    cluster.add_argument("--through-slot", required=True, type=int)
    cluster.add_argument("--exclude-service", default=[], action="append", type=address)
    cluster.add_argument("--non-service-funder", default=[], action="append", type=address)
    args = parser.parse_args()
    if args.command == "scan" and not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    if args.command in ("backfill", "positions", "score", "cluster") and not 0 <= args.from_slot <= args.through_slot < 2**63:
        parser.error("Expected a valid inclusive slot range")
    if args.command == "backfill" and args.max_credits < 1:
        parser.error("--max-credits must be positive")
    if args.command == "score" and args.as_of.utcoffset() is None:
        parser.error("--as-of must include a timezone")

    logging.basicConfig(level=logging.INFO)
    try:
        settings = Settings.from_env()
    except ValueError as error:
        _LOG.error("%s", error)
        raise SystemExit(1) from None
    with redact_logs(settings.secret_values()):
        try:
            ok = asyncio.run(run(settings, args))
        except Exception:
            _LOG.exception("Wallet command failed")
            raise SystemExit(1) from None
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
