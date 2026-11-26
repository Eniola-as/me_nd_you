"""How each card plays (owner, 2026-11-26). Mixed deals cards from every
mode, and each plays its own mode's way. The type comes from stored data
only, never the text: the mode, and the kind for Truth or Dare cards and
for Mixed cards (game migration 0013, from data/mixed_card_types.tsv; a
Mixed card without a kind is a plain question)."""

from .truth_or_dare import DARE, TRUTH

QUESTION, WOULD, CHALLENGE = "question", "would", "challenge"
# The kinds a Mixed card may have; none means a plain question.
MIXED_KINDS = [(TRUTH, "Truth"), (DARE, "Dare"), (CHALLENGE, "Challenge")]
MIXED = "mixed"  # The Mixed mode's value in Question.MODES.

_BY_MODE = {"questions": QUESTION, "spicy": QUESTION, "would": WOULD, "challenge": CHALLENGE}


def card_type(card):
    """QUESTION (both answer, then reveal), WOULD (both pick, then reveal),
    TRUTH (the player answers), DARE or CHALLENGE (the player does it)."""
    mode, kind = card.get("mode"), card.get("kind") or ""
    if mode in ("truth", MIXED) and kind in (TRUTH, DARE, CHALLENGE):
        return kind
    return _BY_MODE.get(mode, QUESTION)
