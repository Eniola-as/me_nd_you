"""Emoji Decoder (owner, 2026-11-28): both players race to decode the same
emoji puzzle; the first correct guess scores.

The puzzles are the owner's file, data/emoji_puzzles.tsv (game migration
0015). This module holds what both the puzzles and the game need: the
mode, the difficulties, the points and how a guess is compared."""

import re
import unicodedata

MODE = "emoji"  # A play mode of its own: no questions, no custom prompts.
LABEL = "Emoji Decoder"

EASY, MEDIUM, HARD = "easy", "medium", "hard"
DIFFICULTIES = [(EASY, "Easy"), (MEDIUM, "Medium"), (HARD, "Hard")]  # Easiest first.
POINTS = {EASY: 2, MEDIUM: 3, HARD: 4}

PER_ROUND = 10
# Round 1, then every rematch: how many of each difficulty, and what a hint
# costs. A correct answer always scores at least 1.
FIRST_ROUND = {EASY: 5, MEDIUM: 4, HARD: 1}
LATER_ROUNDS = {MEDIUM: 5, HARD: 5}
HINT_COST = {1: 1}  # Round 1; every later round costs LATER_HINT_COST.
LATER_HINT_COST = 2
TRIES = 3


def round_plan(number):
    """{difficulty: how many} for this round (1 is the first)."""
    return FIRST_ROUND if number == 1 else LATER_ROUNDS


def hint_cost(number):
    return HINT_COST.get(number, LATER_HINT_COST)


def points(difficulty, round_number, hinted):
    """What a correct answer scores."""
    base = POINTS[difficulty]
    return max(1, base - hint_cost(round_number)) if hinted else base


_LEADING_ARTICLE = re.compile(r"^(a|an|the) ")


def normalise(text):
    """A guess or an answer, compared without case, accents, punctuation,
    extra spaces or a leading "a", "an" or "the"."""
    text = unicodedata.normalize("NFKD", (text or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = " ".join(re.sub(r"[^\w\s]", " ", text).split())
    return _LEADING_ARTICLE.sub("", text)


def accepted(answer, alternatives):
    """The normalised forms a correct guess may take."""
    return sorted({form for form in (normalise(answer), *(normalise(a) for a in alternatives)) if form})
