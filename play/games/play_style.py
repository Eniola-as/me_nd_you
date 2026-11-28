"""Race and Team up: one play-style layer for every game with right
answers, points or a timer (owner, 2026-11-28). Emoji Decoder is the
first game on it; the open conversation modes (Questions, Truth or Dare,
Challenges, Spicy Only, Mixed, Would You Rather) never get a style.

Race: each player scores for themselves; where both guess the same thing,
the first correct gets full points and a second correct half, rounded up.
Team up: one shared score, and the team tries to beat its best round.

The layer owns what every such game shares: the two styles, the scoring
rule, the double final item of each round, the 3-in-a-row streak, "So
close!", three rounds to a game, and who leads. Each game supplies only
its items, its answer check, its points, its timer and its rounds; the
shape a game is played in (play.games.guess_together for guessing the
same item together) puts the two together. Pure functions only."""

import math

RACE, TEAM = "race", "team"
STYLES = (RACE, TEAM)
LABELS = {RACE: "Race", TEAM: "Team up"}

ROUNDS_PER_GAME = 3
STREAK_FIRE = 3  # In a row: the 🔥 shows.
CLOSE_LIMIT = 3  # "So close!" answers per player per item that cost no try.
CLOSE_MIN_LENGTH = 5  # Shorter answers are never "close".
REVEAL_MS = 3_000  # The reveal card, unless both tap Next sooner.
# An open page nudges the server when its timer reaches 0. Settled later
# than this, nobody's page was there: the next item waits on "Ready?".
AWAY_AFTER_MS = 10_000
# Someone whose page closed this recently is still "in the space": a reload
# or a quick reconnect shouldn't stop the game.
PRESENCE_GRACE_MS = 10_000
SLOTS = ("1", "2")


def is_final(index, total):
    """The last item of a round, worth double for everyone."""
    return total > 0 and index == total - 1


def award(base, place=1, final=False, hint_cost=0):
    """Points for a correct answer: the base (doubled on the final item);
    half of it, rounded up, for the second to get it; then the hint's
    cost. A correct answer always scores at least 1."""
    points = base * (2 if final else 1)
    if place == 2:
        points = math.ceil(points / 2)
    return max(1, points - hint_cost)


def streak_after(streak, solved):
    """A solved item adds one; one that ended unsolved starts again."""
    return streak + 1 if solved else 0


def on_fire(streak):
    return streak >= STREAK_FIRE


def one_edit(guess, answer):
    """Exactly one letter added, removed, swapped with its neighbour or
    changed: "So close!"."""
    if guess == answer or abs(len(guess) - len(answer)) > 1:
        return False
    if len(guess) == len(answer):
        diffs = [i for i, (a, b) in enumerate(zip(guess, answer)) if a != b]
        if len(diffs) == 1:
            return True
        return (len(diffs) == 2 and diffs[1] == diffs[0] + 1
                and guess[diffs[0]] == answer[diffs[1]] and guess[diffs[1]] == answer[diffs[0]])
    short, long = sorted((guess, answer), key=len)
    for i in range(len(long)):
        if long[:i] + long[i + 1:] == short:
            return True
    return False


def is_close(guess, forms):
    """One edit away from an accepted form of 5 letters or more."""
    return any(len(form) >= CLOSE_MIN_LENGTH and one_edit(guess, form) for form in forms)


def is_new_best(score, best):
    """A Team up round beats the space's best (a round with nothing never
    counts)."""
    return score > (best or 0)


def leader(scores):
    """The slot with more points, or None for a tie."""
    first, second = (scores[slot] for slot in SLOTS)
    return None if first == second else ("1" if first > second else "2")


def relative(slot, viewer_slot):
    """A slot as one player sees it: "you", "partner" or None."""
    if slot is None:
        return None
    return "you" if slot == str(viewer_slot) else "partner"
