import logging
from io import StringIO

from mi.core.config import Settings
from mi.core.logging import redact_logs


def test_logging_masks_messages_arguments_urls_and_tracebacks() -> None:
    database_url = "postgresql://mi:dummy%40password@db.example/mi"
    redis_url = "redis://:dummy-redis@redis.example/0"
    bot_token = "123:dummy-telegram"
    settings = Settings.from_env(
        {
            "DATABASE_URL": database_url,
            "REDIS_URL": redis_url,
            "TELEGRAM_BOT_TOKEN": bot_token,
            "HELIUS_API_KEY": "dummy-helius",
            "JUPITER_API_KEY": "dummy-jupiter",
        }
    )
    output = StringIO()
    handler = logging.StreamHandler(output)
    formatter = logging.Formatter("%(levelname)s %(message)s")
    handler.setFormatter(formatter)
    logger = logging.Logger("test.redaction")
    logger.addHandler(handler)

    with redact_logs(settings.secret_values(), logger):
        logger.warning("providers %s", {"helius": "dummy-helius", "jupiter": "dummy-jupiter"})
        logger.warning("connections %s %s", database_url, redis_url)
        logger.warning("bot request https://example.test/bot%s", bot_token)
        try:
            raise RuntimeError("connection rejected dummy@password and dummy%40password")
        except RuntimeError:
            logger.exception("connection failed with dummy-redis")

    text = output.getvalue()
    assert "WARNING providers" in text
    assert "RuntimeError: connection rejected [REDACTED] and [REDACTED]" in text
    for secret in settings.secret_values():
        assert secret not in text
    assert handler.formatter is formatter
