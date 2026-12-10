"""Money helpers. Amounts are Decimal end to end; never float."""

from decimal import ROUND_HALF_UP, Decimal
from typing import ClassVar

# ISO 4217 minor units where they differ from 2.
_MINOR_UNITS = {"JPY": 0, "KRW": 0, "VND": 0, "CLP": 0, "ISK": 0, "BHD": 3, "KWD": 3, "OMR": 3, "JOD": 3, "TND": 3}

ZERO = Decimal("0")


def minor_units(currency: str) -> int:
    return _MINOR_UNITS.get(currency.upper(), 2)


def round_money(amount: Decimal, currency: str) -> Decimal:
    exponent = Decimal(1).scaleb(-minor_units(currency))
    return amount.quantize(exponent, rounding=ROUND_HALF_UP)


def to_decimal(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        raise TypeError("float amounts are not allowed; pass str or Decimal")
    return Decimal(str(value))


class CurrencyAmounts:
    """Mixin for Pydantic models: rounds the listed Decimal fields to the model's `currency` minor units,
    so APIs return 285.11 rather than the database's numeric(18,4) 285.1100."""

    money_fields: ClassVar[tuple[str, ...]] = ()

    def model_post_init(self, __context: object) -> None:
        currency = getattr(self, "currency", None)
        if not currency:
            return
        for name in self.money_fields:
            value = getattr(self, name, None)
            if isinstance(value, Decimal):
                object.__setattr__(self, name, round_money(value, currency))
