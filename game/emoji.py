"""Emoji Decoder (owner, 2026-11-28): both players decode the same emoji
puzzle, in Race or Team up (play.games.play_style).

The puzzles are the owner's file, data/emoji_puzzles.tsv (game migration
0015). This module holds what both the puzzles and the game need: the
mode, the difficulties, the points, the timers, the tries and how a guess
is compared."""

import re
import unicodedata

MODE = "emoji"  # A play mode of its own: no questions, no custom prompts.
LABEL = "Emoji Decoder"

EASY, MEDIUM, HARD = "easy", "medium", "hard"
DIFFICULTIES = [(EASY, "Easy"), (MEDIUM, "Medium"), (HARD, "Hard")]  # Easiest first.
POINTS = {EASY: 2, MEDIUM: 3, HARD: 4}

SECONDS = {EASY: 45, MEDIUM: 60, HARD: 75}  # The server keeps the time (owner, 2026-11-28).
RACE_TRIES = 3  # Each.
TEAM_TRIES = 5  # Between them.

PER_ROUND = 10
# Round 1, then every later round: how many of each difficulty, and what a
# hint costs.
FIRST_ROUND = {EASY: 5, MEDIUM: 4, HARD: 1}
LATER_ROUNDS = {MEDIUM: 5, HARD: 5}
HINT_COST = {1: 1}  # Round 1; every later round costs LATER_HINT_COST.
LATER_HINT_COST = 2


def round_plan(number):
    """{difficulty: how many} for this round (1 is the first)."""
    return FIRST_ROUND if number == 1 else LATER_ROUNDS


def hint_cost(number):
    return HINT_COST.get(number, LATER_HINT_COST)


def words(answer):
    """How many words the answer has, shown from the start ("2 words")."""
    return len((answer or "").split())


ARTICLES = {"a", "an", "the"}
_DROPPED = re.compile(r"['’‘`.]")  # Gone without a trace: "don't" is "dont".


def _words(text):
    """Lowercase words without accents or punctuation; "&" reads as "and"."""
    text = unicodedata.normalize("NFKD", (text or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = _DROPPED.sub("", text.replace("&", " and "))
    return re.sub(r"[\W_]+", " ", text).split()


def normalise(text):
    """A guess or an answer as compared (owner, 2026-11-28): no case,
    accents, punctuation or spaces at all, "&" as "and", and no leading
    "a", "an" or "the" (unless that is all there is). "aso ebi", "aso-ebi"
    and "Asoebi" are the same."""
    words = _words(text)
    if len(words) > 1 and words[0] in ARTICLES:
        words = words[1:]
    return "".join(words)


def accepted(answer, alternatives):
    """The normalised forms a correct guess may take."""
    return sorted({form for form in (normalise(answer), *(normalise(a) for a in alternatives)) if form})


_TONES_AND_VARIATIONS = re.compile("[\U0001F3FB-\U0001F3FF︎️]")


def emoji_key(text):
    """A puzzle's emoji, compared without skin tones or variation marks: two
    puzzles may not share one (owner, 2026-11-28)."""
    return _TONES_AND_VARIATIONS.sub("", text or "")


def hint_leaks(answer, alternatives, hint):
    """The answer and alternatives found inside the hint, ignoring case,
    accents, punctuation and spaces. A puzzle must have none."""
    squashed = "".join(_words(hint))
    return [form for form in (answer, *alternatives) if normalise(form) and normalise(form) in squashed]
