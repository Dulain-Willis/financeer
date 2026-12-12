"""Money: exact dollar amounts as whole cents, and how the pages show them.

Amounts are never floats. In the app, positive cents = money in and negative
= money out (Plaid's opposite sign is flipped once, in plaid_adapter).
"""
from decimal import Decimal, InvalidOperation


def to_cents(dollars: Decimal | int | str) -> int:
    """Exact dollars as whole cents: Decimal("12.34") -> 1234, 45 -> 4500, "1.5" -> 150.
    Raises ValueError for a float, something that is not a number, or more than 2 decimals."""
    if isinstance(dollars, float):
        raise ValueError("amounts must be exact (Decimal), not float")
    try:
        cents = Decimal(dollars) * 100
    except InvalidOperation:
        raise ValueError(f"not an amount: {dollars!r}") from None
    if not cents.is_finite() or cents != cents.to_integral_value():
        raise ValueError(f"not a whole number of cents: {dollars!r}")
    return int(cents)


def signed(cents: int) -> str:
    """1234 -> '+$12.34' (money in), -285000 -> '-$2,850.00' (money out)."""
    sign = "+" if cents > 0 else "-" if cents < 0 else ""
    whole, rest = divmod(abs(cents), 100)
    return f"{sign}${whole:,}.{rest:02d}"


def unsigned(cents: int) -> str:
    """An amount with no direction sign: 145000 -> '$1,450.00'; below zero (more
    refunded than spent) -> '-$20.00'."""
    return signed(cents).lstrip("+")


def for_input(cents: int | None) -> str:
    """An amount as plain dollars for an amount field, ready to edit: 25000 -> '250.00',
    123456 -> '1234.56' (no $ or commas); None -> '' (an empty field)."""
    if cents is None:
        return ""
    whole, rest = divmod(abs(cents), 100)
    return f"{'-' if cents < 0 else ''}{whole}.{rest:02d}"
