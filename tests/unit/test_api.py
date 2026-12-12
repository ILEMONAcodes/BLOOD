import asyncio
from http import HTTPStatus

from httpx import ASGITransport, AsyncClient, Response

from mi.api.main import app


def test_health_reports_api_liveness() -> None:
    async def request_health() -> Response:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get("/health")

    response = asyncio.run(request_health())

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"status": "ok"}
