import argparse
import asyncio
import logging
import os
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mi.core.config import Settings
from mi.core.logging import redact_logs
from mi.db.connection import database_url
from mi.decode.pump_layouts import WRAPPED_SOL
from mi.market.recorder import audit_window, run_recorder, tick_at, utc_now
from mi.providers.jupiter import JupiterMarket, raw_amount

_LOG = logging.getLogger("mi.market")
_ADDRESS = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")
_AUDIT_LENGTH = timedelta(hours=48)


def snapshot_config(env: Mapping[str, str]) -> tuple[dict[str, int], str | None, timedelta]:
    targets = {}
    for entry in env.get("SNAPSHOT_TARGETS", "").split(","):
        mint, _, units = entry.strip().partition(":")
        if mint == WRAPPED_SOL or mint in targets or not _ADDRESS.fullmatch(mint):
            raise ValueError("SNAPSHOT_TARGETS requires unique non-SOL mints followed by raw sell amounts")
        try:
            amount = raw_amount(units)
            if amount == 0:
                raise ValueError
        except ValueError:
            raise ValueError("SNAPSHOT_TARGETS requires a positive raw sell amount for each mint") from None
        targets[mint] = amount
    taker = env.get("SNAPSHOT_TAKER", "").strip() or None
    if taker is not None and not _ADDRESS.fullmatch(taker):
        raise ValueError("SNAPSHOT_TAKER must be a Solana public address")
    try:
        seconds = int(env.get("SNAPSHOT_INTERVAL_SECONDS", "300"))
        if not 60 <= seconds <= 3600 or int(_AUDIT_LENGTH.total_seconds()) % seconds:
            raise ValueError
    except ValueError:
        raise ValueError("SNAPSHOT_INTERVAL_SECONDS must divide 48 hours and be between 60 and 3600") from None
    return targets, taker, timedelta(seconds=seconds)


async def run(settings: Settings, audit_start: str | None) -> bool:
    targets, taker, interval = snapshot_config(os.environ)
    start = None
    if audit_start is not None:
        start = datetime.fromisoformat(audit_start)
        if start.utcoffset() != timedelta(0) or start != tick_at(start, interval):
            raise ValueError("Audit start must be UTC and aligned to the snapshot interval")
        start = start.astimezone(UTC)
        if start + _AUDIT_LENGTH > utc_now():
            raise ValueError("The 48-hour audit window has not elapsed")
    elif settings.jupiter_api_key is None:
        raise ValueError("JUPITER_API_KEY is required to record snapshots")

    engine = create_async_engine(database_url(settings), hide_parameters=True)
    sessions = async_sessionmaker(engine)
    try:
        if start is not None:
            async with sessions() as session:
                return await audit_window(session, targets, taker, start, start + _AUDIT_LENGTH, interval)
        assert settings.jupiter_api_key is not None
        async with httpx.AsyncClient() as http:
            await run_recorder(sessions, JupiterMarket(http, settings.jupiter_api_key), targets, taker, interval)
        return True
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Record token snapshots or audit a completed 48-hour UTC window")
    parser.add_argument("--audit-start", metavar="UTC_TIMESTAMP")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        settings = Settings.from_env()
    except ValueError as error:
        _LOG.error("%s", error)
        raise SystemExit(1) from None
    with redact_logs(settings.secret_values()):
        try:
            ok = asyncio.run(run(settings, args.audit_start))
        except Exception:
            _LOG.exception("Snapshot command failed")
            raise SystemExit(1) from None
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
