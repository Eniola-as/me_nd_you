"""Comfort levels (owner, 2026-10-28): Sweet, or Spicy for explicit and
sexual content. Each partner sets their own; the couple plays at the lower of
the two, and no card above that level reaches either of them."""

import re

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


# A first guess for custom questions from before comfort levels, which the
# couple reviews (owner, 2026-11-26): explicit or sexual words suggest Spicy,
# anything else Sweet. It is only a suggestion; until someone confirms, the
# question counts as Spicy.
_SPICY_WORDS = re.compile(
    r"\b(sex|sexy|sexual\w*|naked|nudes?|orgasm\w*|kink\w*|horny|foreplay|erotic\w*|lingerie|"
    r"strip\w*|undress\w*|moan\w*|arous\w*|turns? (?:you|me) on|turned on|in bed|fantas(?:y|ies)|"
    r"take off|clothes off|clothing|neck|thighs?|lick\w*|naughty|seduc\w*|sensual\w*|make out|making out)\b",
    re.IGNORECASE,
)


def suggest(text):
    return SPICY if _SPICY_WORDS.search(text or "") else SWEET
