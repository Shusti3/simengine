"""Seeded draws. Every random value in the engine comes from here.

A draw is a pure function of a seed and a key. The same inputs give the same
value on every machine and in every order of execution, so two runs can be
compared event by event and a twin shares the life of its member. Nothing in
the engine calls `random` or reads a clock.
"""

from __future__ import annotations

import hashlib
import math

PPM = 1_000_000


def _h(seed: int, key: tuple) -> int:
    raw = repr((int(seed),) + tuple(key)).encode("utf-8")
    return int.from_bytes(hashlib.sha256(raw).digest()[:8], "big")


def draw_ppm(seed: int, *key) -> int:
    """A whole number in [0, 1,000,000)."""
    return _h(seed, key) % PPM


def draw_bool(seed: int, p_ppm: int, *key) -> bool:
    """True with probability p_ppm parts per million."""
    return draw_ppm(seed, *key) < p_ppm


def draw_int(seed: int, lo: int, hi: int, *key) -> int:
    """A whole number in [lo, hi], both ends included."""
    if hi < lo:
        raise ValueError("draw_int: hi < lo")
    return lo + _h(seed, key) % (hi - lo + 1)


def draw_choice(seed: int, seq, *key):
    if not seq:
        raise ValueError("draw_choice: empty sequence")
    return seq[_h(seed, key) % len(seq)]


def draw_weighted(seed: int, weights, *key) -> int:
    """Index drawn in proportion to non-negative whole-number weights."""
    total = sum(weights)
    if total <= 0:
        raise ValueError("draw_weighted: weights sum to zero")
    x = _h(seed, key) % total
    acc = 0
    for i, w in enumerate(weights):
        acc += w
        if x < acc:
            return i
    return len(weights) - 1


def draw_logistic(seed: int, scale: int, *key) -> int:
    """Whole-number logistic noise with the given scale (0 gives no noise).

    Used only by actors, never by the kernel.
    """
    if scale <= 0:
        return 0
    u = (draw_ppm(seed, *key) + 0.5) / PPM
    return int(round(scale * math.log(u / (1.0 - u))))
