import os
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Literal, cast
from urllib.parse import unquote, urlsplit

from pydantic import SecretStr

HELIUS_FREE_REQUESTS_PER_SECOND = 10
HELIUS_FREE_CREDITS = 1_000_000


@dataclass(frozen=True, slots=True)
class Settings:
    trading_mode: Literal["paper", "live"] = "paper"
    database_url: SecretStr | None = None
    redis_url: SecretStr | None = None
    helius_api_key: SecretStr | None = None
    helius_rpc_requests_per_second: int = HELIUS_FREE_REQUESTS_PER_SECOND
    helius_rpc_credit_budget: int = HELIUS_FREE_CREDITS
    ingest_addresses: tuple[str, ...] = ()
    ingest_stream_capacity: int = 10_000
    wallet_monitor_addresses: tuple[str, ...] = ()
    jupiter_api_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_allowed_user_ids: frozenset[int] = frozenset()

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        mode = env.get("TRADING_MODE", "paper")
        if mode not in ("paper", "live"):
            raise ValueError("TRADING_MODE must be paper or live")

        helius_key = env.get("HELIUS_API_KEY", "").strip()
        jupiter_key = env.get("JUPITER_API_KEY", "").strip()
        bot_token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
        return cls(
            trading_mode=cast(Literal["paper", "live"], mode),
            database_url=_connection_url(env, "DATABASE_URL", ("postgresql", "postgresql+asyncpg", "postgresql+psycopg")),
            redis_url=_connection_url(env, "REDIS_URL", ("redis", "rediss")),
            helius_api_key=SecretStr(helius_key) if helius_key else None,
            helius_rpc_requests_per_second=_environment_int(
                env, "HELIUS_RPC_REQUESTS_PER_SECOND", HELIUS_FREE_REQUESTS_PER_SECOND, minimum=1
            ),
            helius_rpc_credit_budget=_environment_int(
                env, "HELIUS_RPC_CREDIT_BUDGET", HELIUS_FREE_CREDITS, minimum=0
            ),
            ingest_addresses=tuple(dict.fromkeys(filter(None, map(str.strip, env.get("INGEST_ADDRESSES", "").split(","))))),
            ingest_stream_capacity=_environment_int(env, "INGEST_STREAM_CAPACITY", 10_000, minimum=1),
            wallet_monitor_addresses=tuple(dict.fromkeys(
                filter(None, map(str.strip, env.get("WALLET_MONITOR_ADDRESSES", "").split(",")))
            )),
            jupiter_api_key=SecretStr(jupiter_key) if jupiter_key else None,
            telegram_bot_token=SecretStr(bot_token) if bot_token else None,
            telegram_allowed_user_ids=_allowed_user_ids(env.get("TELEGRAM_ALLOWED_USER_IDS", "")),
        )

    def secret_values(self) -> Iterator[str]:
        for secret in (self.helius_api_key, self.jupiter_api_key, self.telegram_bot_token):
            if secret is not None:
                yield secret.get_secret_value()

        for connection in (self.database_url, self.redis_url):
            if connection is not None:
                url = connection.get_secret_value()
                yield url
                if password := urlsplit(url).password:
                    yield password
                    yield unquote(password)


def _environment_int(env: Mapping[str, str], name: str, default: int, *, minimum: int) -> int:
    if name not in env:
        return default
    try:
        value = int(env[name])
    except ValueError:
        raise ValueError(f"{name} must be an integer at least {minimum}") from None
    if value < minimum:
        raise ValueError(f"{name} must be an integer at least {minimum}")
    return value


def _connection_url(
    env: Mapping[str, str], name: str, schemes: tuple[str, ...]
) -> SecretStr | None:
    value = env.get(name)
    if value is None:
        return None

    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise ValueError(f"{name} must be a valid connection URL") from None
    if url.scheme not in schemes or not url.hostname or port == 0:
        raise ValueError(f"{name} must be a valid connection URL")
    return SecretStr(value)


def _allowed_user_ids(value: str) -> frozenset[int]:
    if not value.strip():
        return frozenset()

    user_ids = set()
    for part in value.split(","):
        user_id = part.strip()
        if not user_id.isascii() or not user_id.isdecimal():
            raise ValueError("TELEGRAM_ALLOWED_USER_IDS must contain positive integer IDs")
        try:
            parsed = int(user_id)
        except ValueError:
            raise ValueError("TELEGRAM_ALLOWED_USER_IDS must contain positive integer IDs") from None
        if parsed == 0:
            raise ValueError("TELEGRAM_ALLOWED_USER_IDS must contain positive integer IDs")
        user_ids.add(parsed)
    return frozenset(user_ids)
