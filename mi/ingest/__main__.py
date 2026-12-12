import asyncio
import logging
import re

import httpx
from redis.asyncio import Redis

from mi.core.config import Settings
from mi.core.logging import redact_logs
from mi.ingest.runner import run_address
from mi.ingest.store import RedisIngestStore
from mi.providers.helius import HeliusClient
from mi.providers.helius_stream import HeliusLogs

_LOG = logging.getLogger("mi.ingest")
_SOLANA_ADDRESS = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")


async def run(settings: Settings) -> None:
    if not 1 <= len(settings.ingest_addresses) <= 5:
        raise ValueError("INGEST_ADDRESSES must contain one to five Solana addresses")
    if any(
        not _SOLANA_ADDRESS.fullmatch(address) for address in settings.ingest_addresses
    ):
        raise ValueError("INGEST_ADDRESSES contains an invalid Solana address")
    if settings.redis_url is None:
        raise ValueError("REDIS_URL is required for ingestion")
    if settings.helius_api_key is None:
        raise ValueError("HELIUS_API_KEY is required for ingestion")

    async with (
        Redis.from_url(
            settings.redis_url.get_secret_value(),
            socket_connect_timeout=5,
            socket_timeout=10,
            max_connections=8,
            decode_responses=True,
        ) as redis,
        httpx.AsyncClient() as http,
        asyncio.TaskGroup() as tasks,
    ):
        store = RedisIngestStore(redis, settings.ingest_stream_capacity)
        history = HeliusClient(http, settings)
        logs = HeliusLogs(settings.helius_api_key)
        for address in settings.ingest_addresses:
            tasks.create_task(run_address(address, history, logs, store))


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
            _LOG.exception("Ingestor stopped")
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
