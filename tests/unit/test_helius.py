import asyncio
import json
import logging
import traceback
from decimal import Decimal
from pathlib import Path
from typing import cast
from urllib.parse import quote_plus

import httpx
import pytest

from mi.core.config import Settings
from mi.providers.helius import HeliusClient, HeliusCreditLimitError, HeliusError

_KEY = "dummy/helius?key"


@pytest.fixture
def rpc_fixtures() -> dict[str, dict[str, object]]:
    path = Path(__file__).parents[1] / "fixtures" / "helius_rpc.json"
    return cast(dict[str, dict[str, object]], json.loads(path.read_text(encoding="utf-8")))


class FakeClock:
    now = 0

    def __init__(self) -> None:
        self.delays: list[float] = []

    def monotonic_ns(self) -> int:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.delays.append(seconds)
        self.now += round(seconds * 1_000_000_000)


def test_helius_settings_default_to_free_tier() -> None:
    settings = Settings.from_env({})
    assert settings.helius_rpc_requests_per_second == 10
    assert settings.helius_rpc_credit_budget == 1_000_000


@pytest.mark.parametrize(
    ("name", "value"),
    [("HELIUS_RPC_REQUESTS_PER_SECOND", "0"), ("HELIUS_RPC_CREDIT_BUDGET", "-1"),
     ("HELIUS_RPC_CREDIT_BUDGET", "1.5")],
)
def test_helius_settings_reject_invalid_limits(name: str, value: str) -> None:
    with pytest.raises(ValueError, match=name):
        Settings.from_env({name: value})


def test_documented_reads_and_credential_redaction(
    rpc_fixtures: dict[str, dict[str, object]], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="httpx")
    requests: list[dict[str, object]] = []
    fixtures = iter(["slot", "signatures", "transaction", "missing_transaction"])

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.host == "mainnet.helius-rpc.com"
        assert request.url.params["api-key"] == _KEY
        payload = json.loads(request.content)
        requests.append(payload)
        return httpx.Response(200, json=rpc_fixtures[next(fixtures)] | {"id": payload["id"]})

    async def verify() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = HeliusClient(http, Settings.from_env({"HELIUS_API_KEY": _KEY}))
            assert await client.get_slot() == 341197053
            signatures = await client.get_signatures_for_address("fixture-address", before="old", until="stop", limit=2)
            assert signatures[0]["signature"] == "fixture-signature"
            transaction = await client.get_transaction("fixture-signature")
            assert transaction is not None
            meta = cast(dict[str, list[dict[str, dict[str, object]]]], transaction["meta"])
            amount = meta["postTokenBalances"][0]["uiTokenAmount"]["uiAmount"]
            assert isinstance(amount, Decimal) and amount == Decimal("0.000000001")
            assert await client.get_transaction("missing-signature") is None
            assert client.estimated_credits == 4

    asyncio.run(verify())
    assert [request["id"] for request in requests] == [1, 2, 3, 4]
    assert [request["method"] for request in requests] == [
        "getSlot", "getSignaturesForAddress", "getTransaction", "getTransaction"
    ]
    assert requests[1]["params"] == [
        "fixture-address", {"commitment": "finalized", "limit": 2, "before": "old", "until": "stop"}
    ]
    assert requests[2]["params"] == [
        "fixture-signature", {"commitment": "finalized", "encoding": "json", "maxSupportedTransactionVersion": 1}
    ]
    assert "api-key=[REDACTED]" in caplog.text
    assert _KEY not in caplog.text and quote_plus(_KEY) not in caplog.text


def test_rate_limit_and_budget_hold_for_concurrent_calls(
    rpc_fixtures: dict[str, dict[str, object]],
) -> None:
    clock = FakeClock()
    dispatched: list[int] = []

    def respond(request: httpx.Request) -> httpx.Response:
        dispatched.append(clock.now)
        return httpx.Response(200, json=rpc_fixtures["slot"] | {"id": json.loads(request.content)["id"]})

    async def verify() -> None:
        settings = Settings.from_env({
            "HELIUS_API_KEY": _KEY, "HELIUS_RPC_REQUESTS_PER_SECOND": "2", "HELIUS_RPC_CREDIT_BUDGET": "3"
        })
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = HeliusClient(http, settings, clock=clock.monotonic_ns, sleep=clock.sleep)
            results = await asyncio.gather(*(client.get_slot() for _ in range(4)), return_exceptions=True)
            assert results[:3] == [341197053] * 3
            assert isinstance(results[3], HeliusCreditLimitError)
            assert client.estimated_credits == 3

    asyncio.run(verify())
    assert dispatched == [0, 0, 1_000_000_000]
    assert clock.delays == [1]


def test_retries_http_rpc_and_transport_errors_and_charges_every_attempt(
    rpc_fixtures: dict[str, dict[str, object]],
) -> None:
    clock = FakeClock()
    request_ids = []

    def respond(request: httpx.Request) -> httpx.Response:
        request_id = json.loads(request.content)["id"]
        request_ids.append(request_id)
        match len(request_ids):
            case 1:
                return httpx.Response(429, headers={"Retry-After": "3"})
            case 2:
                return httpx.Response(200, json=rpc_fixtures["rate_limit"] | {"id": request_id})
            case 3:
                raise httpx.ReadTimeout("sensitive URL", request=request)
            case _:
                return httpx.Response(200, json=rpc_fixtures["slot"] | {"id": request_id})

    async def verify() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = HeliusClient(http, Settings.from_env({"HELIUS_API_KEY": _KEY}), sleep=clock.sleep)
            assert await client.get_slot() == 341197053
            assert client.estimated_credits == 4

    asyncio.run(verify())
    assert request_ids == [1] * 4
    assert clock.delays[0] == 3
    assert 1.5 <= clock.delays[1] <= 2.5
    assert 3 <= clock.delays[2] <= 5


def test_retry_cannot_dispatch_after_the_last_credit_is_reserved() -> None:
    clock = FakeClock()
    dispatched = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal dispatched
        dispatched += 1
        return httpx.Response(503)

    async def verify() -> None:
        settings = Settings.from_env({"HELIUS_API_KEY": _KEY, "HELIUS_RPC_CREDIT_BUDGET": "1"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = HeliusClient(http, settings, sleep=clock.sleep)
            with pytest.raises(HeliusCreditLimitError):
                await client.get_slot()
            assert client.estimated_credits == 1

    asyncio.run(verify())
    assert dispatched == 1


@pytest.mark.parametrize(
    ("scenario", "expected_attempts", "message"),
    [("transport", 5, "transport failure"), ("unauthorized", 1, "HTTP 401"),
     ("rpc", 1, "JSON-RPC error -32602"), ("wrong_id", 1, "invalid JSON-RPC envelope"),
     ("long_retry", 1, "HTTP 429"), ("redirect", 1, "HTTP 307"),
     ("malformed_json", 1, "invalid JSON")],
)
def test_failures_are_bounded_and_do_not_expose_provider_details(
    scenario: str, expected_attempts: int, message: str, rpc_fixtures: dict[str, dict[str, object]]
) -> None:
    clock = FakeClock()

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "mainnet.helius-rpc.com"
        match scenario:
            case "transport":
                raise httpx.ReadTimeout(f"Failed {request.url}", request=request)
            case "unauthorized":
                return httpx.Response(401, text=_KEY)
            case "rpc":
                return httpx.Response(200, json=rpc_fixtures["invalid_params"] | {
                    "error": {"code": -32602, "message": _KEY}
                })
            case "wrong_id":
                return httpx.Response(200, json=rpc_fixtures["slot"] | {"id": 99})
            case "long_retry":
                return httpx.Response(429, headers={"Retry-After": "90"})
            case "redirect":
                return httpx.Response(307, headers={"Location": "https://example.test/"})
            case _:
                return httpx.Response(200, content=b'{"result":NaN}')

    async def verify() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), follow_redirects=True) as http:
            client = HeliusClient(http, Settings.from_env({"HELIUS_API_KEY": _KEY}), sleep=clock.sleep)
            with pytest.raises(HeliusError, match=message) as error:
                await client.get_slot()
            formatted = "".join(traceback.format_exception(error.value))
            assert _KEY not in formatted and quote_plus(_KEY) not in formatted
            assert client.estimated_credits == expected_attempts
            assert len(clock.delays) == expected_attempts - 1

    asyncio.run(verify())
