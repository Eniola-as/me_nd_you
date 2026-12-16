"""The bet round (owner, 2026-12-13; the Claude Doc "Who Knows Who Best:
the bet round"): round 3 of Who Knows Who Best and of every Guess
Together game (Emoji Decoder). Each player has 10 hearts for the round and
puts 0 to 3 on each question ("How sure?"). A right answer scores its
points plus the hearts, a wrong one loses the hearts, and the round's
score never drops below 0. Hearts left at the end are worth nothing; a
question that is skipped, or a bet that never settles, costs nothing; no
bet is 0. The final question's double is for its points only. Bets stay
in the server's state until the question's reveal.

Pure functions; each game keeps its own scoring and calls these."""

BET_ROUND = 3
HEARTS = 10  # A round's budget.
MOST = 3  # On one question.
LABELS = {1: "Just a guess", 2: "Pretty sure", 3: "I know this one"}


def is_bet_round(number):
    return number == BET_ROUND


def _whole(hearts):
    return isinstance(hearts, int) and not isinstance(hearts, bool)


def validate_bet(hearts, hearts_left):
    """The hearts a player may put on this question, or ActionInvalid."""
    from . import ActionInvalid

    if not _whole(hearts) or not 0 <= hearts <= MOST:
        raise ActionInvalid(f"Pick 0 to {MOST} hearts.")
    if hearts > hearts_left:
        raise ActionInvalid(f"You have {hearts_left} left.")
    return hearts


def settle(correct, base_points, hearts, final):
    """The score change for one settled bet: the points (doubled on the
    final question) plus the hearts if right, minus the hearts if wrong. A
    game whose own points already carry the double passes final=False."""
    if not _whole(hearts) or not 0 <= hearts <= MOST:
        raise ValueError(f"hearts must be 0 to {MOST}")
    if correct:
        return base_points * (2 if final else 1) + hearts
    return -hearts


def floor_round(score):
    """A bet round's score, which never drops below 0."""
    return max(0, score)
