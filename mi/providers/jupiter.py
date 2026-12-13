"""Read-only Jupiter market observations."""

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal

import httpx
from pydantic import SecretStr

from mi.decode.pump_layouts import WRAPPED_SOL

_TOKENS = "https://api.jup.ag/tokens/v2/search"
_ORDER = "https://api.jup.ag/swap/v2/order"
MAX_AMOUNT = 2**64 - 1
_ADDRESS = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")
_REFERENCE = re.compile(r"[A-Za-z0-9._:-]{1,160}")


class JupiterError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class TokenMetrics:
    liquidity_usd: Decimal | None = None
    holder_count: int | None = None
    top_holders_pct: Decimal | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class SellQuote:
    status: Literal["buildable", "route_only", "unbuildable", "unavailable"]
    out_amount: int | None = None
    min_out_amount: int | None = None
    slippage_bps: int | None = None
    price_impact_pct: Decimal | None = None


@dataclass(frozen=True, slots=True)
class LamportCharge:
    kind: Literal["signature", "priority", "rent"]
    lamports: int
    payer: str | None


@dataclass(frozen=True, slots=True)
class OrderEvidence:
    request_id: str
    out_amount: int
    min_out_amount: int
    charges: tuple[LamportCharge, ...]
    expires_at: datetime | None


def raw_amount(value: object) -> int:
    if not isinstance(value, str) or not (
        1 <= len(value) <= 20 and value.isascii() and value.isdecimal()
    ):
        raise ValueError("Invalid raw amount")
    number = int(value)
    if number > MAX_AMOUNT:
        raise ValueError("Raw amount exceeds uint64")
    return number


def _number(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        return None
    number = Decimal(value)
    return number if number.is_finite() and -(10**30) <= number <= 10**30 else None


def _timestamp(value: object) -> datetime | None:
    if isinstance(value, str):
        try:
            stamp = datetime.fromisoformat(value)
            return stamp if stamp.tzinfo is not None else None
        except ValueError:
            pass
    return None


class JupiterMarket:
    def __init__(self, http: httpx.AsyncClient, api_key: SecretStr) -> None:
        self._http = http
        self._api_key = api_key
        self._next_request = 0.0

    async def _read(self, url: str, params: dict[str, str]) -> object:
        # The recorder calls this client serially. Pace request starts across both APIs.
        loop = asyncio.get_running_loop()
        now = loop.time()
        if self._next_request > now:
            await asyncio.sleep(self._next_request - now)
        self._next_request = loop.time() + 1
        try:
            async with asyncio.timeout(8):
                response = await self._http.get(
                    url, params=params, headers={"x-api-key": self._api_key.get_secret_value()},
                    follow_redirects=False,
                )
        except (httpx.RequestError, TimeoutError):
            raise JupiterError("Jupiter request failed") from None
        if response.status_code != 200:
            raise JupiterError(f"Jupiter returned HTTP {response.status_code}")
        try:
            return json.loads(response.content, parse_float=Decimal)
        except (ValueError, ArithmeticError, RecursionError):
            raise JupiterError("Jupiter returned invalid JSON") from None

    async def token_metrics(self, mint: str) -> TokenMetrics:
        rows = await self._read(_TOKENS, {"query": mint})
        if not isinstance(rows, list):
            raise JupiterError("Jupiter returned invalid token search results")
        matches = [row for row in rows if isinstance(row, dict) and row.get("id") == mint]
        if len(matches) != 1:
            raise JupiterError("Jupiter did not return a unique matching token")
        row = matches[0]
        audit = row.get("audit")
        concentration = _number(audit.get("topHoldersPercentage")) if isinstance(audit, dict) else None
        liquidity = _number(row.get("liquidity"))
        holders = row.get("holderCount")
        return TokenMetrics(
            liquidity_usd=liquidity if liquidity is not None and liquidity >= 0 else None,
            holder_count=holders if type(holders) is int and 0 <= holders < 2**63 else None,
            top_holders_pct=concentration if concentration is not None and 0 <= concentration <= 100 else None,
            updated_at=_timestamp(row.get("updatedAt")),
        )

    async def sell_quote(self, mint: str, amount: int, taker: str | None) -> SellQuote:
        quote, _ = await self._order_quote(mint, WRAPPED_SOL, amount, taker)
        return quote

    async def archive_order(
        self, input_mint: str, output_mint: str, amount: int, taker: str,
    ) -> OrderEvidence:
        quote, row = await self._order_quote(input_mint, output_mint, amount, taker)
        if quote.status != "buildable" or quote.out_amount is None or quote.min_out_amount is None:
            raise JupiterError("Jupiter could not assemble the quote for the taker")
        request_id = row.get("requestId")
        if not isinstance(request_id, str) or not _REFERENCE.fullmatch(request_id):
            raise JupiterError("Jupiter quote request identity is missing")

        raw_expiry = row.get("expireAt")
        expiry = _timestamp(raw_expiry)
        if raw_expiry not in (None, "") and expiry is None:
            raise JupiterError("Jupiter quote expiration is invalid")

        charges = (
            _charge(row, "signature", "signatureFee"),
            _charge(row, "priority", "prioritizationFee"),
            _charge(row, "rent", "rentFee"),
        )
        return OrderEvidence(request_id, quote.out_amount, quote.min_out_amount, charges, expiry)

    async def _order_quote(
        self, input_mint: str, output_mint: str, amount: int, taker: str | None,
    ) -> tuple[SellQuote, dict[str, object]]:
        params = {"inputMint": input_mint, "outputMint": output_mint, "amount": str(amount), "swapMode": "ExactIn"}
        if taker is not None:
            params["taker"] = taker
        row = await self._read(_ORDER, params)
        if not isinstance(row, dict) or any(
            row.get(key) != value for key, value in params.items() if key != "amount"
        ):
            raise JupiterError("Jupiter quote did not match the request")
        try:
            in_amount = raw_amount(row.get("inAmount"))
            out_amount = raw_amount(row.get("outAmount"))
            minimum = raw_amount(row.get("otherAmountThreshold"))
        except ValueError:
            raise JupiterError("Jupiter returned invalid quote amounts") from None
        route = row.get("routePlan")
        bps = row.get("slippageBps")
        impact = _number(row.get("priceImpact"))
        if (
            in_amount != amount or not 0 < minimum <= out_amount or not isinstance(route, list)
            or not route or type(bps) is not int or not 0 <= bps <= 10_000 or impact is None
        ):
            raise JupiterError("Jupiter did not return a usable quote")
        transaction = row.get("transaction")
        if taker is None and "transaction" in row and transaction is None:
            status: Literal["buildable", "route_only", "unbuildable", "unavailable"] = "route_only"
        elif taker is not None and isinstance(transaction, str):
            status = "buildable" if transaction else "unbuildable"
        else:
            raise JupiterError("Jupiter returned an unexpected transaction status")
        return SellQuote(status, out_amount, minimum, bps, impact), row


def _charge(
    row: dict[str, object], kind: Literal["signature", "priority", "rent"], prefix: str,
) -> LamportCharge:
    amount, payer = row.get(f"{prefix}Lamports"), row.get(f"{prefix}Payer")
    if type(amount) is not int or not 0 <= amount <= MAX_AMOUNT:
        raise JupiterError("Jupiter quote fee amount is missing or invalid")
    if payer is not None and (not isinstance(payer, str) or not _ADDRESS.fullmatch(payer)):
        raise JupiterError("Jupiter quote fee payer is invalid")
    if amount and payer is None:
        raise JupiterError("Jupiter quote is missing a nonzero fee payer")
    return LamportCharge(kind, amount, payer)
