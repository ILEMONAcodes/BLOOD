import argparse
import asyncio
import hashlib
import logging
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from mi.backtest.delay import Limits
from mi.backtest.quote_io import load_quote_archive
from mi.backtest.report import copy_delay_report
from mi.core.config import Settings
from mi.core.logging import redact_logs
from mi.db.connection import database_url

_LOG = logging.getLogger("mi.backtest")


async def run(settings: Settings, args: argparse.Namespace) -> None:
    raw = args.quotes.read_bytes()
    try:
        archive = load_quote_archive(raw, json_lines=args.quotes.suffix == ".jsonl")
    except ValidationError as error:
        details = "; ".join(f"{'.'.join(map(str, issue['loc']))} {issue['msg']}" for issue in error.errors())
        raise ValueError(f"Invalid quote archive. {details}") from None
    limits = Limits(
        args.capital_lamports, args.trade_lamports, args.position_cap_lamports, args.exposure_cap_lamports,
        args.max_open_positions, args.stop_bps, args.entry_slippage_bps, args.exit_slippage_bps,
    )
    engine = create_async_engine(database_url(settings), hide_parameters=True)
    try:
        async with AsyncSession(engine) as session:
            report = await copy_delay_report(
                session, archive, hashlib.sha256(raw).hexdigest(), limits, score_time=args.score_as_of,
                training_end_slot=args.train_through_slot, start_slot=args.from_slot, end_slot=args.through_slot,
                start=args.start, end=args.end, approval_seconds=args.approval_seconds, top=args.top,
            )
        print(report)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Write a copy-delay experiment report in Markdown")
    parser.add_argument("--quotes", type=Path, required=True)
    parser.add_argument("--score-as-of", type=datetime.fromisoformat, required=True)
    parser.add_argument("--train-through-slot", type=int, required=True)
    parser.add_argument("--from-slot", type=int, required=True)
    parser.add_argument("--through-slot", type=int, required=True)
    parser.add_argument("--start", type=datetime.fromisoformat, required=True)
    parser.add_argument("--end", type=datetime.fromisoformat, required=True)
    parser.add_argument("--approval-seconds", type=int, required=True)
    parser.add_argument("--capital-lamports", type=int, required=True)
    parser.add_argument("--trade-lamports", type=int, required=True)
    parser.add_argument("--position-cap-lamports", type=int, required=True)
    parser.add_argument("--exposure-cap-lamports", type=int, required=True)
    parser.add_argument("--max-open-positions", type=int, required=True)
    parser.add_argument("--stop-bps", type=int, required=True)
    parser.add_argument("--entry-slippage-bps", type=int, default=300)
    parser.add_argument("--exit-slippage-bps", type=int, default=1000)
    parser.add_argument("--top", type=int, default=5)
    args = parser.parse_args()
    try:
        settings = Settings.from_env()
    except ValueError as error:
        _LOG.error("%s", error)
        raise SystemExit(1) from None
    with redact_logs(settings.secret_values()):
        try:
            asyncio.run(run(settings, args))
        except (OSError, ValueError) as error:
            _LOG.error("%s", error)
            raise SystemExit(1) from None
        except Exception:
            _LOG.exception("The experiment could not be calculated")
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
