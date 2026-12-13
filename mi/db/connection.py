from sqlalchemy.engine import URL, make_url

from mi.core.config import Settings


def database_url(settings: Settings) -> URL:
    if settings.database_url is None:
        raise ValueError("DATABASE_URL is required for database operations")
    url = make_url(settings.database_url.get_secret_value())
    use_psycopg = url.drivername == "postgresql+psycopg" or "channel_binding" in url.query
    if "ssl" in url.query and "sslmode" in url.query:
        raise ValueError("DATABASE_URL must specify TLS using one of ssl or sslmode")
    driver = "postgresql+psycopg" if use_psycopg else "postgresql+asyncpg"
    original = "ssl" if use_psycopg else "sslmode"
    target = "sslmode" if use_psycopg else "ssl"
    if original in url.query:
        url = url.update_query_dict({target: url.query[original]}).difference_update_query([original])
    return url.set(drivername=driver)
