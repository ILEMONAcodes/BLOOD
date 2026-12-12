from decimal import Decimal

import pytest

from mi.core.money import BaseUnits, parse_decimal


def test_money_keeps_integer_units_and_exact_decimals() -> None:
    assert BaseUnits(10**24) == 10**24
    assert BaseUnits(-5) == -5
    assert parse_decimal("0.000000001") == Decimal("0.000000001")
    assert parse_decimal(25) == Decimal(25)
    assert parse_decimal(Decimal("0.005")) == Decimal("0.005")


@pytest.mark.parametrize("value", [0.5, 2.0, float("inf"), True, None])
def test_money_rejects_floats_and_other_inexact_inputs(value: object) -> None:
    with pytest.raises(TypeError):
        BaseUnits(value)
    with pytest.raises(TypeError):
        parse_decimal(value)


@pytest.mark.parametrize("value", ["abc", "NaN", "Infinity", Decimal("-Infinity")])
def test_decimal_rejects_invalid_and_nonfinite_values(value: object) -> None:
    with pytest.raises(ValueError):
        parse_decimal(value)
