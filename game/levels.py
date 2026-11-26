"""Comfort levels (owner, 2026-10-28): Sweet, or Spicy for explicit and
sexual content. Each partner sets their own; the couple plays at the lower of
the two, and no card above that level reaches either of them."""

SWEET, SPICY = "sweet", "spicy"
LEVELS = [(SWEET, "Sweet"), (SPICY, "Spicy")]  # Lowest first.
RANK = {value: rank for rank, (value, _) in enumerate(LEVELS)}
LABELS = dict(LEVELS)


def lowest(levels):
    """The level a group plays at: the lowest of its members' settings.
    With no settings at all, Sweet."""
    return min(levels, key=RANK.__getitem__, default=SWEET)


def allowed(level):
    """The card levels shown at this level: it and every level below it."""
    return [value for value, _ in LEVELS if RANK[value] <= RANK[level]]
