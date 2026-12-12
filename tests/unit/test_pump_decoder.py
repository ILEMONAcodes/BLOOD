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
    actual = [{"kind": "swap", **asdict(swap)} for swap in result.swaps]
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
