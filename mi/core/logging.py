import logging
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager


class RedactingFormatter(logging.Formatter):
    """Mask known credentials after the message and traceback are formatted."""

    def __init__(self, formatter: logging.Formatter, secrets: Iterable[str]) -> None:
        super().__init__()
        self._formatter = formatter
        values = sorted({value for value in secrets if value}, key=len, reverse=True)
        self._pattern = re.compile("|".join(map(re.escape, values))) if values else None

    def format(self, record: logging.LogRecord) -> str:
        message = self._formatter.format(record)
        if self._pattern is None:
            return message
        return self._pattern.sub("[REDACTED]", message)


@contextmanager
def redact_logs(secrets: Iterable[str], *loggers: logging.Logger) -> Iterator[None]:
    """Apply redaction to the installed handlers for an application's lifetime."""
    values = tuple(secrets)
    root = logging.getLogger()
    fallback = None
    if not root.handlers:
        fallback = logging.StreamHandler()
        root.addHandler(fallback)

    handlers = {handler for logger in (root, *loggers) for handler in logger.handlers}
    original = {handler: handler.formatter for handler in handlers}
    try:
        for handler, formatter in original.items():
            handler.setFormatter(RedactingFormatter(formatter or logging.Formatter(), values))
        yield
    finally:
        for handler, formatter in original.items():
            handler.setFormatter(formatter)
        if fallback is not None:
            root.removeHandler(fallback)
            fallback.close()
