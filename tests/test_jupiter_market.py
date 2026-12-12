import asyncio
from datetime import timedelta
from typing import Literal

import httpx
import pytest
from pydantic import SecretStr

from mi.decode.pump_layouts import WRAPPED_SOL
from mi.market.__main__ import snapshot_config
from mi.providers.jupiter import JupiterError, JupiterMarket

_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
_TAKER = "11111111111111111111111111111111"


@pytest.mark.parametrize(
    ("taker", "transaction", "expected"),
    [(None, None, "route_only"), (_TAKER, "", "unbuildable"), (_TAKER, "unsigned-fixture", "buildable")],
)
def test_sell_quote_preserves_transaction_status(
    taker: str | None, transaction: str | None, expected: str,
) -> None:
    async def verify() -> None:
        def fixture(request: httpx.Request) -> httpx.Response:
            assert request.url.params.get("taker") == taker
            return httpx.Response(200, json={
                "inputMint": _MINT, "outputMint": WRAPPED_SOL, "inAmount": "500",
                "outAmount": "70", "otherAmountThreshold": "66", "swapMode": "ExactIn",
                "slippageBps": 500, "priceImpact": -1.25, "routePlan": [{"swapInfo": {}}],
                "taker": taker, "transaction": transaction,
            })

        async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as http:
            quote = await JupiterMarket(http, SecretStr("fixture")).sell_quote(_MINT, 500, taker)
            assert quote.status == expected and quote.out_amount == 70 and quote.min_out_amount == 66

    asyncio.run(verify())


@pytest.mark.parametrize("mint", ["unrelated-mint", _MINT])
def test_sell_quote_rejects_mismatched_or_invalid_amounts(mint: str) -> None:
    async def verify() -> None:
        def fixture(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={
                "inputMint": mint, "outputMint": WRAPPED_SOL, "inAmount": "501",
                "outAmount": "70", "otherAmountThreshold": "66", "swapMode": "ExactIn",
                "slippageBps": 500, "priceImpact": -1, "routePlan": [{"swapInfo": {}}],
                "transaction": None,
            })

        async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as http:
            with pytest.raises(JupiterError, match="match|usable"):
                await JupiterMarket(http, SecretStr("fixture")).sell_quote(_MINT, 500, None)

    asyncio.run(verify())


@pytest.mark.parametrize("response", ["empty", "partial"])
def test_token_search_preserves_missing_metrics(response: Literal["empty", "partial"]) -> None:
    async def verify() -> None:
        rows = [] if response == "empty" else [{"id": _MINT, "holderCount": 0, "audit": None, "liquidity": -1}]
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json=rows)),
        ) as http:
            market = JupiterMarket(http, SecretStr("fixture"))
            if response == "empty":
                with pytest.raises(JupiterError, match="matching token"):
                    await market.token_metrics(_MINT)
            else:
                metrics = await market.token_metrics(_MINT)
                assert metrics.holder_count == 0 and metrics.liquidity_usd is None
                assert metrics.top_holders_pct is None and metrics.updated_at is None

    asyncio.run(verify())


def test_snapshot_configuration_requires_unique_mints_and_raw_amounts() -> None:
    assert snapshot_config({"SNAPSHOT_TARGETS": f"{_MINT}:500"}) == ({_MINT: 500}, None, timedelta(minutes=5))
    for targets in ("", f"{_MINT}:0", f"{_MINT}:1.5", f"{WRAPPED_SOL}:10", f"{_MINT}:1,{_MINT}:2"):
        with pytest.raises(ValueError, match="SNAPSHOT_TARGETS"):
            snapshot_config({"SNAPSHOT_TARGETS": targets})
