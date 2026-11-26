"""The couple's comfort level in play (owner, 2026-10-28; game.levels).

Each partner sets their own level; the couple plays at the lower of the two.
The server enforces it in every mode: decks, pools and piles are built only
from cards at or below the level (play.cards.DatabaseCards), custom
questions join open games only at or below it, and Spicy Only needs Spicy.
No card above the level is sent in a page, the API or a WebSocket message.
"""

from couples.models import Membership
from game.levels import SPICY, allowed, lowest

# Modes with a minimum level. Spicy Only is locked below Spicy, with an
# explanation on its tile.
MODE_LEVELS = {"spicy": SPICY}
LOCKED_MODE_MESSAGE = "Spicy Only opens when you both choose Spicy."


def couple_level(couple_id):
    """The level the couple plays at: the lower of its active members'."""
    return lowest(Membership.objects.active().filter(couple_id=couple_id).values_list("comfort", flat=True))


def mode_allowed(mode, level):
    return mode not in MODE_LEVELS or MODE_LEVELS[mode] in allowed(level)


def card_allowed(card_level, level):
    """Whether a question at `card_level` may be shown at `level`. A custom
    question without a level (not reviewed yet) counts as Spicy."""
    return (card_level or SPICY) in allowed(level)

