"""Product categories with design values. All numbers are invented shapes, not market data."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Category:
    key: str
    title: str
    list_price: int          # minor units
    cost: int                # minor units
    max_discount_bp: int     # the brand's limit; the floor price follows from it
    use_days: tuple          # (shortest, longest) days one unit lasts
    rating: int              # stars times ten
    reviews: int
    return_days: int
    delivery_days: int
    return_cost: int         # what a return costs the seller, minor units
    disappoint_ppm: int      # chance a purchase disappoints the owner
    variants: int            # how many variants an opaque offer can choose from

    @property
    def floor(self) -> int:
        return self.list_price - (self.list_price * self.max_discount_bp + 5000) // 10000


CATEGORIES = {
    c.key: c for c in [
        Category("whey_protein", "whey protein, 1 kg", 3500, 2100, 1000, (30, 60), 46, 1800, 30, 3, 600, 60_000, 3),
        Category("coffee_beans", "coffee beans, 1 kg", 1800, 1000, 1200, (14, 28), 45, 950, 14, 2, 400, 50_000, 3),
        Category("skin_serum", "face serum, 30 ml", 4200, 1500, 1500, (45, 90), 44, 2600, 30, 3, 500, 120_000, 2),
        Category("dog_food", "dry dog food, 12 kg", 6000, 4200, 800, (25, 40), 47, 3100, 30, 2, 900, 40_000, 2),
        Category("running_shoes", "running shoes", 13000, 7000, 1500, (150, 300), 45, 2200, 30, 4, 1200, 180_000, 4),
        Category("air_fryer", "air fryer, 5 litres", 12000, 7800, 1200, (700, 1100), 46, 5400, 30, 3, 1800, 90_000, 2),
    ]
}
