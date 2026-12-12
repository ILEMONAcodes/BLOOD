import argparse
import asyncio
import logging
from urllib.parse import quote

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mi.bot.runner import poll
from mi.core.config import Settings
from mi.core.logging import redact_logs
from mi.db.breaker import kill_buys
from mi.db.connection import database_url
from mi.providers.telegram import TelegramClient

_LOG = logging.getLogger("mi.bot")


async def run(settings: Settings, *, kill: bool) -> None:
    if not kill and (settings.telegram_bot_token is None or not settings.telegram_allowed_user_ids):
        raise ValueError("TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_USER_IDS are required to run the bot")
    engine = create_async_engine(database_url(settings), hide_parameters=True)
    sessions = async_sessionmaker(engine)
    try:
        if kill:
            async with sessions.begin() as session:
                state = await kill_buys(session)
            _LOG.info("%s buy breaker %s. New buys blocked.", settings.trading_mode.upper(), state)
            return

        assert settings.telegram_bot_token is not None
        async with httpx.AsyncClient(timeout=httpx.Timeout(35, connect=5)) as http:
            await poll(TelegramClient(http, settings.telegram_bot_token), sessions, settings)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Telegram bot or stop buys directly from the server")
    parser.add_argument("--kill", action="store_true", help="Persist the buy stop in PostgreSQL and exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    try:
        settings = Settings.from_env()
    except ValueError as error:
        _LOG.error("%s", error)
        raise SystemExit(1) from None
    secrets = list(settings.secret_values())
    if settings.telegram_bot_token is not None:
        secrets.append(quote(settings.telegram_bot_token.get_secret_value(), safe=""))
    with redact_logs(secrets):
        try:
            asyncio.run(run(settings, kill=args.kill))
        except Exception:
            _LOG.exception("Telegram bot command failed")
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
