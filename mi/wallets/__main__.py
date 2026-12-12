import argparse
import asyncio
import logging
import re
from urllib.parse import urlsplit

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mi.core.config import Settings
from mi.core.logging import redact_logs
from mi.db.connection import database_url
from mi.providers.helius import HeliusClient
from mi.wallets.discovery import discover_in_pool, record_leaderboard_candidate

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

        async with httpx.AsyncClient() as http:
            count, incomplete = await discover_in_pool(
                sessions, HeliusClient(http, settings), mint=args.mint, pool=args.pool, limit=args.limit,
            )
        _LOG.info("New on-chain sources: %d. Transactions with incomplete evidence: %d", count, incomplete)
        return incomplete == 0
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Discover Solana wallet candidates and record their sources")
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan", help="Scan recent finalized signatures for a tracked token pool")
    scan.add_argument("--mint", required=True, type=address)
    scan.add_argument("--pool", required=True, type=address)
    scan.add_argument("--limit", type=int, default=20, help="Maximum recent signatures to request (default 20)")
    leaderboard = commands.add_parser("add-leaderboard", help="Save an unverified public leaderboard lead")
    leaderboard.add_argument("--wallet", required=True, type=address)
    leaderboard.add_argument("--source-url", required=True, type=public_url)
    args = parser.parse_args()
    if args.command == "scan" and not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")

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
            _LOG.exception("Wallet discovery command failed")
            raise SystemExit(1) from None
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
