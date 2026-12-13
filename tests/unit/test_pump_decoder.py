import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

import pytest

from mi.decode.pump import DecodeError, decode_transaction

_FIXTURES = Path(__file__).parents[1] / "fixtures" / "pump"
_AUDIT = json.loads((_FIXTURES / "explorer-audit.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", _AUDIT, ids=[row["signature"][:12] for row in _AUDIT])
def test_matches_explorer_review(case: dict[str, object]) -> None:
    payload = json.loads(
        (_FIXTURES / f"{case['signature']}.json").read_text(), parse_float=Decimal
    )

    result = decode_transaction(payload)

    assert not result.issues
    actual = []
    for swap in result.swaps:
        evidence = asdict(swap)
        assert evidence.pop("routing_fee_lamports") == 0
        actual.append({"kind": "swap", **evidence})
    actual.extend(
        {"kind": "migration", **asdict(migration)} for migration in result.migrations
    )
    assert isinstance(case["observations"], list)
    assert len(actual) == len(case["observations"])
    assert all(observation in actual for observation in case["observations"])


def test_failed_transaction_is_not_decoded() -> None:
    payload = json.loads((_FIXTURES / f"{_AUDIT[0]['signature']}.json").read_text())
    payload["meta"]["err"] = {"InstructionError": [3, {"Custom": 6000}]}

    result = decode_transaction(payload)

    assert not (result.swaps or result.migrations or result.issues)


def test_successful_transaction_without_executed_event_is_reported() -> None:
    payload = json.loads((_FIXTURES / f"{_AUDIT[1]['signature']}.json").read_text())
    payload["meta"]["innerInstructions"] = []

    result = decode_transaction(payload)

    assert not result.swaps
    assert [issue.reason for issue in result.issues] == [
        "Expected one matching Pump event CPI"
    ]


def test_missing_status_is_rejected() -> None:
    with pytest.raises(DecodeError, match="Missing transaction status"):
        decode_transaction({"meta": {}})


def test_trade_event_needs_matching_token_transfer() -> None:
    payload = json.loads((_FIXTURES / f"{_AUDIT[1]['signature']}.json").read_text())
    group = next(
        group for group in payload["meta"]["innerInstructions"] if group["index"] == 4
    )
    group["instructions"][0]["data"] = ""

    result = decode_transaction(payload)

    assert not result.swaps
    assert [issue.reason for issue in result.issues] == [
        "Base-token transfers disagree with the executed event"
    ]


def test_migrate_v2_matches_created_pool_and_mint() -> None:
    payload = json.loads(
        (_FIXTURES / "migration-v2.json").read_text(), parse_float=Decimal
    )

    result = decode_transaction(payload)

    assert not result.issues
    (migration,) = result.migrations
    assert migration.mint == "CH7DfswzQS3YTRsdoGBkpJj7Rd27uzPDVocMSPS1yKUD"
    assert migration.pool == "GcYiWdgWrDnm2hRJQ2ZLARDqQSF4ivKf57GPkitymjQH"
    assert (migration.base_amount, migration.quote_amount) == (
        201576600035587,
        87234857407,
    )


def test_pumpswap_sell_v2_matches_executed_transfer() -> None:
    payload = json.loads(
        (_FIXTURES / "amm-sell-v2.json").read_text(), parse_float=Decimal
    )

    result = decode_transaction(payload)

    assert not result.issues
    (swap,) = result.swaps
    assert swap.side == "sell"
    assert (swap.base_amount, swap.quote_amount, swap.wallet_quote_transfer) == (
        255632051561,
        368177843,
        363759708,
    )


def test_non_sol_curve_is_out_of_scope() -> None:
    payload = json.loads(
        (_FIXTURES / "non-sol-curve.json").read_text(), parse_float=Decimal
    )

    result = decode_transaction(payload)

    assert not (result.swaps or result.migrations)
    assert [issue.reason for issue in result.issues] == [
        "Swap does not have exactly one SOL side"
    ]
