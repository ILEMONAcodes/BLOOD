import asyncio
import json
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from mi.backtest.capture import capture_quotes
from mi.backtest.quote_io import load_quote_archive
from mi.decode.pump_layouts import WRAPPED_SOL
from mi.providers.jupiter import JupiterMarket

_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
_TAKER = "CNf2NzgTKJ6rqvYimgCTFfWN59i23VaL1QKYd5DeHLvo"
_SPONSOR = "6Z91Dgiz9E44bMW11rQuMBjt1NwwPoQGXFNZieGfVtAb"


def test_quote_capture_is_bounded_and_writes_paired_sizes_and_fee_provenance(tmp_path: Path) -> None:
    async def verify() -> None:
        observed: list[tuple[str, str, str]] = []

        def fixture(request: httpx.Request) -> httpx.Response:
            assert request.method == "GET" and request.url.path == "/swap/v2/order"
            assert request.headers["x-api-key"] == "fixture"
            params = request.url.params
            assert params["taker"] == _TAKER and params["swapMode"] == "ExactIn"
            observed.append((params["inputMint"], params["outputMint"], params["amount"]))
            side = "buy" if params["inputMint"] == WRAPPED_SOL else "sell"
            row: dict[str, object] = {
                "inputMint": params["inputMint"], "outputMint": params["outputMint"], "inAmount": params["amount"],
                "outAmount": "102" if side == "buy" else "1005",
                "otherAmountThreshold": "100" if side == "buy" else "1000",
                "swapMode": "ExactIn", "taker": _TAKER, "routePlan": [{"swapInfo": {}}],
                "slippageBps": 100, "priceImpact": -1.2, "transaction": "fixture-transaction-bytes",
                "requestId": f"order-{len(observed)}",
                "signatureFeeLamports": 5, "signatureFeePayer": _TAKER,
                "prioritizationFeeLamports": 10, "prioritizationFeePayer": _SPONSOR,
                "rentFeeLamports": 50, "rentFeePayer": _TAKER,
            }
            if len(observed) == 3:
                row.pop("rentFeePayer")
            return httpx.Response(200, json=row)

        output = tmp_path / "capture.jsonl"
        async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as http:
            market = JupiterMarket(http, SecretStr("fixture"))
            await capture_quotes(
                market, output, mints=[_MINT], taker=_TAKER, trade_lamports=1000,
                request_budget=3, prior_sizes={_MINT: [80]},
            )
            with pytest.raises(FileExistsError):
                await capture_quotes(
                    market, output, mints=[_MINT], taker=_TAKER, trade_lamports=1000,
                    request_budget=3, prior_sizes={},
                )

        assert observed == [(WRAPPED_SOL, _MINT, "1000"), (_MINT, WRAPPED_SOL, "100"), (_MINT, WRAPPED_SOL, "80")]
        raw = output.read_bytes()
        assert b"fixture-transaction-bytes" not in raw and b"x-api-key" not in raw
        archive = load_quote_archive(raw, json_lines=True)
        buy, paired_sell, unavailable = archive.quotes
        assert archive.source == "jupiter-swap-v2" and archive.taker == _TAKER
        assert buy.side == "buy" and buy.min_out_amount == 100 and buy.reference == "order-1"
        assert paired_sell.side == "sell" and paired_sell.input_amount == buy.min_out_amount
        assert paired_sell.fee_lamports == 55 and paired_sell.fee_charges is not None
        assert [charge.payer for charge in paired_sell.fee_charges] == [_TAKER, _SPONSOR, _TAKER]
        assert unavailable.status == "unavailable" and unavailable.fee_lamports is None

        lines = raw.splitlines()
        tampered = json.loads(lines[1])
        tampered["fee_lamports"] = 1
        with pytest.raises(ValidationError, match="taker fee must match"):
            load_quote_archive(b"\n".join([lines[0], json.dumps(tampered).encode()]), json_lines=True)

    asyncio.run(verify())
