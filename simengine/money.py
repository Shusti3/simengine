"""Money is a whole number of minor units. A rate is a whole number of basis points.

No floats: an amount of 3500 with currency USD is $35.00, and a rate of 500 is
5%. Every function refuses anything that is not an int.
"""

from __future__ import annotations

BP = 10_000


def _ints(*values) -> None:
    for v in values:
        if isinstance(v, bool) or not isinstance(v, int):
            raise TypeError(f"money must be a whole number, got {v!r}")


def div_round(n: int, d: int) -> int:
    """n / d rounded half away from zero, with whole numbers only."""
    _ints(n, d)
    if d == 0:
        raise ZeroDivisionError("div_round by zero")
    if d < 0:
        n, d = -n, -d
    if n >= 0:
        return (2 * n + d) // (2 * d)
    return -((2 * -n + d) // (2 * d))


def apply_bp(amount: int, bp: int) -> int:
    """The share `bp` (basis points) of `amount`."""
    _ints(amount, bp)
    return div_round(amount * bp, BP)


def discounted(amount: int, bp: int) -> int:
    """`amount` after a discount of `bp` basis points."""
    return amount - apply_bp(amount, bp)


def ratio_bp(part: int, whole: int) -> int:
    """`part` as basis points of `whole`."""
    _ints(part, whole)
    if whole == 0:
        raise ZeroDivisionError("ratio_bp of zero")
    return div_round(part * BP, whole)


def fmt(amount: int, currency: str = "USD") -> str:
    _ints(amount)
    sign = "-" if amount < 0 else ""
    a = abs(amount)
    return f"{sign}{a // 100}.{a % 100:02d} {currency}"
