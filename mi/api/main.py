import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from mi.core.config import Settings
from mi.core.logging import redact_logs


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings.from_env()
    app.state.settings = settings
    with redact_logs(
        settings.secret_values(), logging.getLogger("uvicorn"), logging.getLogger("uvicorn.access")
    ):
        yield


app = FastAPI(title="Meme Intelligence", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    """Report that the API process can serve requests."""
    return {"status": "ok"}
