from decimal import Decimal, InvalidOperation


class BaseUnits(int):
    """An integer amount in the smallest unit of an asset."""

    def __new__(cls, value: object) -> "BaseUnits":
        if not isinstance(value, int) or isinstance(value, bool):
            raise TypeError("Base units require an integer")
        return super().__new__(cls, value)


def parse_decimal(value: object) -> Decimal:
    """Parse an exact, finite price or ratio."""
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, str)):
        raise TypeError("Prices and ratios require a Decimal, integer, or decimal string")
    try:
        decimal = Decimal(value)
    except InvalidOperation:
        raise ValueError("Prices and ratios require a valid decimal value") from None
    if not decimal.is_finite():
        raise ValueError("Prices and ratios require a finite decimal value")
    return decimal
