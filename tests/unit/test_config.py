import pytest

from mi.core.config import Settings


def test_paper_and_empty_allowlist_are_defaults() -> None:
    settings = Settings.from_env({})

    assert settings.trading_mode == "paper"
    assert settings.telegram_allowed_user_ids == frozenset()
    assert settings.database_url is None
    assert settings.telegram_bot_token is None


def test_settings_parse_environment_and_mask_sensitive_fields() -> None:
    environment = {
        "DATABASE_URL": "postgresql+asyncpg://service:dummy-db@db.example/mi",
        "REDIS_URL": "rediss://:dummy-redis@redis.example/0",
        "HELIUS_API_KEY": "dummy-helius",
        "JUPITER_API_KEY": "dummy-jupiter",
        "TELEGRAM_BOT_TOKEN": "123:dummy-telegram",
        "TELEGRAM_ALLOWED_USER_IDS": " 321, 123, 321 ",
    }

    settings = Settings.from_env(environment)

    assert settings.telegram_allowed_user_ids == frozenset({123, 321})
    assert settings.database_url is not None
    assert settings.database_url.get_secret_value() == environment["DATABASE_URL"]
    assert settings.helius_api_key is not None
    assert settings.helius_api_key.get_secret_value() == environment["HELIUS_API_KEY"]
    for name in ("DATABASE_URL", "REDIS_URL", "HELIUS_API_KEY", "JUPITER_API_KEY", "TELEGRAM_BOT_TOKEN"):
        assert environment[name] not in repr(settings)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TRADING_MODE", "dummy-secret"),
        ("DATABASE_URL", "postgresql://user:dummy-secret@[invalid"),
        ("DATABASE_URL", "postgresql://user:dummy-secret@db.example:bad/db"),
        ("REDIS_URL", "http://:dummy-secret@redis.example"),
        ("TELEGRAM_ALLOWED_USER_IDS", "1,dummy-secret,2"),
        ("TELEGRAM_ALLOWED_USER_IDS", "1,,2"),
        ("TELEGRAM_ALLOWED_USER_IDS", "0"),
    ],
)
def test_invalid_environment_fails_without_echoing_the_value(name: str, value: str) -> None:
    with pytest.raises(ValueError, match=name) as error:
        Settings.from_env({name: value})

    assert "dummy-secret" not in str(error.value)
