import asyncio
import logging
import re

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mi.core.config import Settings
from mi.core.logging import redact_logs
from mi.db.connection import database_url
from mi.ingest.consumer import SignatureConsumer
from mi.ingest.store import RedisIngestStore
from mi.providers.helius import HeliusClient
from mi.worker.wallets import consume_batch, register_monitored_wallets

_LOG = logging.getLogger("mi.worker")
_ADDRESS = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")


async def run(settings: Settings) -> None:
    addresses = settings.wallet_monitor_addresses
    if not addresses or any(not _ADDRESS.fullmatch(address) for address in addresses):
        raise ValueError("WALLET_MONITOR_ADDRESSES must contain Solana wallet addresses")
    if set(addresses) - set(settings.ingest_addresses):
        raise ValueError("WALLET_MONITOR_ADDRESSES must be included in INGEST_ADDRESSES")
    if settings.redis_url is None:
        raise ValueError("REDIS_URL is required for wallet monitoring")

    engine = create_async_engine(database_url(settings), hide_parameters=True)
    sessions = async_sessionmaker(engine)
    try:
        async with (
            Redis.from_url(
                settings.redis_url.get_secret_value(), decode_responses=True,
                socket_connect_timeout=5, socket_timeout=10, max_connections=4,
            ) as redis,
            httpx.AsyncClient() as http,
        ):
            helius = HeliusClient(http, settings)
            stream = RedisIngestStore(redis, settings.ingest_stream_capacity).stream_key
            async with sessions.begin() as session:
                wallets = await register_monitored_wallets(session, addresses)
            consumer = SignatureConsumer(redis, stream)
            await consumer.initialize()
            while True:
                await consume_batch(consumer, sessions, helius, wallets)
    finally:
        await engine.dispose()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    try:
        settings = Settings.from_env()
    except ValueError as error:
        _LOG.error("Invalid configuration: %s", error)
        raise SystemExit(1) from None
    with redact_logs(settings.secret_values()):
        try:
            asyncio.run(run(settings))
        except Exception:
            _LOG.exception("Wallet worker stopped")
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
