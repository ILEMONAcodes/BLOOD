from sqlalchemy.engine import URL, make_url

from mi.core.config import Settings


def database_url(settings: Settings) -> URL:
    if settings.database_url is None:
        raise ValueError("DATABASE_URL is required for database operations")
    return make_url(settings.database_url.get_secret_value()).set(drivername="postgresql+asyncpg")
