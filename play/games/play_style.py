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


# The scoreboard (owner, 2026-12-03; me_nd_you_review/SCOREBOARD_PLAN.md).
# Nothing in it ever goes down or resets, nothing is pushed or announced
# about it, and nothing is compared with other spaces.

# Stars for a score against the most it could have been (each item solved
# first, with no hint): any points, half of it, four fifths of it.
STARS_HALF, STARS_MOST = (1, 2), (4, 5)
# Titles by puzzles solved in the space, in both styles; each game names them.
TITLE_MILESTONES = (10, 50, 200)
# Badges, earned once and kept, in either style, by either player.
PERFECT_ROUND, HARD_NO_HINT, DOUBLE_FINAL = "perfect_round", "hard_no_hint", "double_final"
BADGE_NAMES = {PERFECT_ROUND: "Perfect round", HARD_NO_HINT: "Hard, no hint", DOUBLE_FINAL: "Double final"}


# The "choose style" step on a game's start screen (Guess Together and Who
# Knows Who Best): either player picks, both see it live, the last pick
# before Start wins. After a Reset, a change is shown to the other player.


def pick_style(state, slot, style):
    from . import ActionInvalid

    if style not in STYLES:
        raise ActionInvalid("Pick Race or Team up.")
    previous = state["previous_style"]
    notice = {"by": slot, "style": style} if previous is not None and style != previous else None
    return dict(state, style=style, style_by=slot, style_notice=notice)


def style_view(state, viewer_slot, default_style):
    """The style step as one player sees it."""
    notice = state["style_notice"]
    return {"style": state["style"], "styles": list(STYLES), "default_style": default_style,
            "style_by": relative(state.get("style_by"), viewer_slot),
            "style_notice": {"style": notice["style"]} if notice and notice["by"] != str(viewer_slot) else None}


def stars(score, possible):
    """0 to 3 stars for a round's (or a game's) score."""
    if score <= 0 or possible <= 0:
        return 0
    if score * STARS_MOST[1] >= possible * STARS_MOST[0]:
        return 3
    if score * STARS_HALF[1] >= possible * STARS_HALF[0]:
        return 2
    return 1


def title_for(solved, names):
    """The highest title reached, or None before the first milestone."""
    reached = [name for milestone, name in zip(TITLE_MILESTONES, names) if solved >= milestone]
    return reached[-1] if reached else None


def next_milestone(solved):
    """Puzzles solved for the next title, or None after the last."""
    return next((milestone for milestone in TITLE_MILESTONES if solved < milestone), None)


def _solvers(result):
    return [slot for slot, place in result["places"].items() if place]


def solved_count(results):
    """Items solved by either player (once each)."""
    return sum(1 for result in results if _solvers(result))


def badges_earned(results, hardest_kind):
    """The badges one finished round earns. Results kept before the
    scoreboard lack kind, final and hinted: they earn only what they prove."""
    earned = set()
    if results and all(_solvers(result) for result in results):
        earned.add(PERFECT_ROUND)
    if any(result.get("kind") == hardest_kind
           and any(result.get("hinted", {}).get(slot) is False for slot in _solvers(result))
           for result in results):
        earned.add(HARD_NO_HINT)
    if any(result.get("final") and _solvers(result) for result in results):
        earned.add(DOUBLE_FINAL)
    return earned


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
