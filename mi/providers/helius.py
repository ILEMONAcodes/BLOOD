import asyncio
import json
import logging
import random
import re
from collections import deque
from collections.abc import Awaitable, Callable
from copy import copy
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from itertools import count
from time import monotonic_ns
from typing import Never, cast

import httpx

from mi.core.config import Settings

_RPC_URL = "https://mainnet.helius-rpc.com/"
_MAX_ATTEMPTS = 5
_MAX_RETRY_DELAY = 30
_NANOSECONDS = 1_000_000_000
_RETRYABLE_HTTP = frozenset({408, 429, 500, 502, 503, 504})
_KEY_IN_LOG = re.compile(r"(https://mainnet\.helius-rpc\.com/[^\s\"']*?[?&]api-key=)[^&\s\"']+")


class HeliusError(RuntimeError):
    """A provider failure with no request URL or response body attached."""


class HeliusCreditLimitError(HeliusError):
    """The client's configured RPC credit budget is exhausted."""


class _RetryableError(HeliusError):
    def __init__(self, message: str, retry_after: float = 0) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class HeliusClient:
    """Read-only HTTP RPC client. The caller owns the HTTP client's lifetime."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        settings: Settings,
        *,
        clock: Callable[[], int] = monotonic_ns,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if settings.helius_api_key is None or not settings.helius_api_key.get_secret_value():
            raise ValueError("HELIUS_API_KEY is required for Helius RPC")
        if settings.helius_rpc_requests_per_second < 1:
            raise ValueError("Helius RPC rate must be positive")
        if settings.helius_rpc_credit_budget < 0:
            raise ValueError("Helius RPC credit budget must be nonnegative")

        self._http = http
        self._key = settings.helius_api_key
        self._rate = settings.helius_rpc_requests_per_second
        self._credit_budget = settings.helius_rpc_credit_budget
        self._estimated_credits = 0
        self._clock = clock
        self._sleep = sleep
        self._attempts: deque[int] = deque()
        self._admission = asyncio.Lock()
        self._request_ids = count(1)

        # HTTPX emits its own INFO log with the full URL, even when callers log nothing.
        logging.getLogger("httpx").addFilter(_redact_helius_url)

    @property
    def estimated_credits(self) -> int:
        """Count one credit per dispatched attempt, including ambiguous failures."""
        return self._estimated_credits

    async def get_slot(self) -> int:
        result = await self._call("getSlot", [{"commitment": "finalized"}])
        if type(result) is not int or result < 0:
            raise HeliusError("Helius getSlot returned an invalid slot")
        return result

    async def get_signatures_for_address(
        self, address: str, *, before: str | None = None, until: str | None = None,
        limit: int = 1000, min_context_slot: int | None = None,
    ) -> list[dict[str, object]]:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Signature page size must be an integer between 1 and 1000")
        options: dict[str, object] = {"commitment": "finalized", "limit": limit}
        if min_context_slot is not None:
            if type(min_context_slot) is not int or not 0 <= min_context_slot < 2**64:
                raise ValueError("Minimum context slot must be an unsigned 64-bit integer")
            options["minContextSlot"] = min_context_slot
        if before is not None:
            options["before"] = before
        if until is not None:
            options["until"] = until
        result = await self._call("getSignaturesForAddress", [address, options])
        if not isinstance(result, list):
            raise HeliusError("Helius returned an invalid signature page")
        for row in result:
            if (
                not isinstance(row, dict)
                or not isinstance(row.get("signature"), str)
                or not row["signature"]
                or type(row.get("slot")) is not int
                or row["slot"] < 0
                or "err" not in row
            ):
                raise HeliusError("Helius returned an invalid signature record")
        return cast(list[dict[str, object]], result)

    async def get_transaction(self, signature: str) -> dict[str, object] | None:
        result = await self._call(
            "getTransaction",
            [signature, {"commitment": "finalized", "encoding": "json", "maxSupportedTransactionVersion": 1}],
        )
        if result is None:
            return None
        if (
            not isinstance(result, dict)
            or type(result.get("slot")) is not int
            or result["slot"] < 0
            or not isinstance(result.get("transaction"), dict)
            or "meta" not in result
            or (result["meta"] is not None and not isinstance(result["meta"], dict))
        ):
            raise HeliusError("Helius returned an invalid transaction record")
        return cast(dict[str, object], result)

    async def _admit_attempt(self) -> None:
        async with self._admission:
            if self._estimated_credits >= self._credit_budget:
                raise HeliusCreditLimitError("Helius RPC credit budget exhausted")
            while True:
                now = self._clock()
                while self._attempts and self._attempts[0] <= now - _NANOSECONDS:
                    self._attempts.popleft()
                if len(self._attempts) < self._rate:
                    self._attempts.append(now)
                    self._estimated_credits += 1
                    return
                await self._sleep((self._attempts[0] + _NANOSECONDS - now) / _NANOSECONDS)

    async def _call(self, method: str, params: list[object]) -> object:
        request_id = next(self._request_ids)
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            await self._admit_attempt()
            try:
                response = await self._http.post(
                    _RPC_URL,
                    params={"api-key": self._key.get_secret_value()},
                    json=payload,
                    follow_redirects=False,
                    timeout=10,
                )
                return _rpc_result(response, request_id)
            except httpx.TransportError:
                failure = _RetryableError("Helius RPC transport failure")
            except httpx.DecodingError:
                raise HeliusError("Helius returned an invalid HTTP response body") from None
            except _RetryableError as error:
                failure = error
            if attempt == _MAX_ATTEMPTS or failure.retry_after > _MAX_RETRY_DELAY:
                raise HeliusError(f"{failure} after {attempt} attempt(s)") from None
            backoff = (2 ** (attempt - 1)) * random.uniform(0.75, 1.25)
            await self._sleep(max(backoff, failure.retry_after))
        raise AssertionError("Helius retry loop exhausted")


def _rpc_result(response: httpx.Response, request_id: int) -> object:
    status = response.status_code
    if status in _RETRYABLE_HTTP:
        raise _RetryableError(f"Helius HTTP {status}", _retry_after(response.headers.get("Retry-After")))
    if not response.is_success:
        raise HeliusError(f"Helius HTTP {status}")
    try:
        body = json.loads(response.content, parse_float=Decimal, parse_constant=_invalid_constant)
    except ValueError:
        raise HeliusError("Helius returned invalid JSON") from None
    if (
        not isinstance(body, dict)
        or body.get("jsonrpc") != "2.0"
        or type(body.get("id")) is not int
        or body["id"] != request_id
        or ("result" in body) == ("error" in body)
    ):
        raise HeliusError("Helius returned an invalid JSON-RPC envelope")
    if "error" in body:
        error = body["error"]
        if not isinstance(error, dict) or type(error.get("code")) is not int:
            raise HeliusError("Helius returned an invalid JSON-RPC error")
        code = error["code"]
        if code == -32005:
            raise _RetryableError(f"Helius JSON-RPC error {code}", _retry_after(response.headers.get("Retry-After")))
        raise HeliusError(f"Helius JSON-RPC error {code}")
    return body["result"]


def _retry_after(value: str | None) -> float:
    if value is None:
        return 0
    if value.isascii() and value.isdecimal():
        return float(value)
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        return max(0.0, (date - datetime.now(UTC)).total_seconds())
    except (ValueError, OverflowError):
        return 0


def _invalid_constant(value: str) -> Never:
    raise ValueError("Non-finite JSON number")


def _redact_helius_url(record: logging.LogRecord) -> bool | logging.LogRecord:
    message = record.getMessage()
    sanitized = _KEY_IN_LOG.sub(r"\1[REDACTED]", message)
    if sanitized == message:
        return True
    safe_record = copy(record)
    safe_record.msg = sanitized
    safe_record.args = ()
    return safe_record
