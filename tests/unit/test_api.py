import asyncio
import logging
from http import HTTPStatus

import pytest
from httpx import ASGITransport, AsyncClient, Response

from mi.api.main import app


def test_health_reports_api_liveness_with_redacted_logs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("HELIUS_API_KEY", "dummy-api-key")

    async def request_health() -> Response:
        async with (
            app.router.lifespan_context(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
        ):
            assert app.state.settings.trading_mode == "paper"
            logging.getLogger("mi.api").warning("logging dummy-api-key")
            return await client.get("/health")

    response = asyncio.run(request_health())

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"status": "ok"}
    assert "logging [REDACTED]" in caplog.text
    assert "dummy-api-key" not in caplog.text
