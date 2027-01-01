"""Prices of models, in nano-dollars per token (whole numbers).

One dollar per million tokens is 1,000 nano-dollars per token. Prices were
read on 2026-12-10 from the provider's price list and can change: pass your
own with `price_in` and `price_out` when in doubt. A model that is not listed
has no price here, and its cost is then reported as unknown, not as zero.
"""

from __future__ import annotations

NANO = 1_000_000_000

# model id -> (input, output) nano-dollars per token
PRICES = {
    "claude-haiku-5-5": (100, 500),
    "claude-sonnet-5-6": (2_000, 10_000),
    "claude-opus-5-6": (4_000, 20_000),
    "claude-opus-5-5": (4_000, 20_000),
    "stand-in": (0, 0),
}
BATCH_DISCOUNT_BP = 5_000     # batches cost half


def price_of(model: str, price_in=None, price_out=None):
    """(input, output) nano-dollars per token, or None when unknown."""
    if price_in is not None and price_out is not None:
        return int(price_in), int(price_out)
    return PRICES.get(model)


def cost_nano(model: str, tokens_in: int, tokens_out: int, *, batch=False, price=None):
    p = price or PRICES.get(model)
    if p is None:
        return None
    c = tokens_in * p[0] + tokens_out * p[1]
    return c * BATCH_DISCOUNT_BP // 10_000 if batch else c


def dollars(nano) -> str:
    if nano is None:
        return "unknown"
    return f"${nano // NANO}.{(nano % NANO) // 10_000_000:02d}"
