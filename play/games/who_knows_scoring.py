"""Who Knows Who Best's scoring (docs/WHO_KNOWS_PLAN.md §2 and §4). Pure
functions; the game (play.games.who_knows) calls them once per question,
after every submission the question needs is in.

Each question's result is a dict the round keeps until the game ends:
round, difficulty, points per slot, right (any points) and full (the
question's full points) per guessing slot, and, where
they apply, the spotlight's subject, Rank It's exact orders and whether it
was a Daily-answer question. The scoreboard reads only these.

Round 1, About me, is the spotlight: one subject per question, taking
turns, and only the other guesses. Rounds 2 (Rank It) and 3 (Predict My
Answer) are both at once: each player answers for themselves and predicts
the other. So a player's question points come to 10 + 20 + 20 = 50 a
game, and Team up's 100 (owner, 2026-12-12). Round 3 is the bet round
(play.games.bet): hearts sit on top, so 60 a player and 120 in Team up
(owner, 2026-12-13). Results keep question points only, so "Perfect
round" and solved never depend on hearts."""

import math

from game.emoji import normalise
from game.who_knows import ABOUT, HARD, MEDIUM, POINTS, PREDICT, RANK, ROUND_KEYS, ROUND_MIX

from . import bet as betting
from . import play_style as style

SLOTS = style.SLOTS
# Each subject's share of About me's 2 easy, 6 medium and 2 hard.
SUBJECT_MIX = {difficulty: count // 2 for difficulty, count in ROUND_MIX[ABOUT].items()}
DAILY_DIFFICULTY = MEDIUM  # A Daily-answer question takes a medium spotlight question's place.
RANK_ITEMS = 4

TITLES = ("Getting Warmer", "Mind Readers", "Know You By Heart")  # At play_style.TITLE_MILESTONES.
PERFECT_ROUND, SPOT_ON, DEEP_CUT = "perfect_round", "spot_on", "deep_cut"
BADGE_NAMES = {PERFECT_ROUND: "Perfect round", SPOT_ON: "Spot on", DEEP_CUT: "Deep cut"}


def points(difficulty):
    if difficulty not in POINTS:
        raise ValueError(f"unknown difficulty {difficulty!r}")
    return POINTS[difficulty]


def other(slot):
    if slot not in SLOTS:
        raise ValueError(f"unknown slot {slot!r}")
    return SLOTS[1] if slot == SLOTS[0] else SLOTS[0]


def _both(values, name):
    if set(values or {}) != set(SLOTS):
        raise ValueError(f"{name} are needed from both players")


def spotlight_subjects(first, count=10):
    """Who each About me question is about: turns, from the first."""
    second = other(first)
    return [first if index % 2 == 0 else second for index in range(count)]


def _spotlight(difficulty, subject, right, daily=False):
    guesser = other(subject)
    worth = points(difficulty) if right else 0
    result = {"round": ABOUT, "difficulty": difficulty, "subject": subject,
              "points": {slot: worth if slot == guesser else 0 for slot in SLOTS}, "right": {guesser: right},
              "full": {guesser: right}}
    if daily:
        result["daily"] = True
    return result


def score_about(difficulty, subject, answer, guess):
    """The guesser scores the question's points if the guess is the
    subject's own answer; the subject never scores on their question."""
    return _spotlight(difficulty, subject, guess == answer)


def daily_matches(guess, answer):
    """A typed guess at a saved Daily answer counts with no tap when it is
    the answer after Emoji Decoder's normalising."""
    form = normalise(guess)
    return bool(form) and form == normalise(answer)


def score_daily(subject, got_it):
    """The subject's "Got it" (or a matching guess) scores a medium
    question's points for the guesser; "Not quite" scores nothing."""
    return _spotlight(DAILY_DIFFICULTY, subject, bool(got_it), daily=True)


def score_predict(difficulty, answers, predictions):
    """Each player scores if their prediction is the other's own answer."""
    _both(answers, "answers")
    _both(predictions, "predictions")
    worth = points(difficulty)
    right = {slot: predictions[slot] == answers[other(slot)] for slot in SLOTS}
    return {"round": PREDICT, "difficulty": difficulty,
            "points": {slot: worth if right[slot] else 0 for slot in SLOTS}, "right": right, "full": dict(right)}


def _check_order(order, items):
    if len(order) != RANK_ITEMS or set(order) != items:
        raise ValueError(f"an order needs all {RANK_ITEMS} items once")


def score_rank(difficulty, orders, predictions):
    """Full points for the other's exact order; otherwise half, rounded up,
    for their top pick; otherwise nothing (approved 11 Dec)."""
    _both(orders, "orders")
    _both(predictions, "predictions")
    worth = points(difficulty)
    scored, exact = {}, {}
    for slot in SLOTS:
        theirs = list(orders[other(slot)])
        _check_order(theirs, set(theirs))
        _check_order(list(predictions[slot]), set(theirs))
        guess = list(predictions[slot])
        exact[slot] = guess == theirs
        scored[slot] = worth if exact[slot] else math.ceil(worth / 2) if guess[0] == theirs[0] else 0
    return {"round": RANK, "difficulty": difficulty, "points": scored,
            "right": {slot: scored[slot] > 0 for slot in SLOTS}, "exact": exact, "full": dict(exact)}


def most(round_, play_style=style.RACE, bet=False):
    """A round's most: one player's in Race, both together in Team up. The
    bet round adds each player's 10 hearts on top (owner, 2026-12-13)."""
    if round_ not in ROUND_KEYS:
        raise ValueError(f"unknown round {round_!r}")
    total = sum(points(difficulty) * count for difficulty, count in ROUND_MIX[round_].items())
    each = total // 2 if round_ == ABOUT else total  # Each player guesses on half the spotlight.
    if bet:
        each += betting.HEARTS
    return each * len(SLOTS) if play_style == style.TEAM else each


def game_most(play_style=style.RACE):
    """50 a player and 100 in Team up, plus the bet round's hearts: 60 and 120."""
    return sum(most(round_, play_style, bet=betting.is_bet_round(number))
               for number, round_ in enumerate(ROUND_KEYS, start=1))


def totals(results):
    """Each player's own points (Race)."""
    return {slot: sum(result["points"][slot] for result in results) for slot in SLOTS}


def team_score(scores):
    """Team up: both players' points together."""
    return sum(scores[slot] for slot in SLOTS)


def race_winner(scores):
    """The slot with more points, or None for a tie."""
    return style.leader(scores)


def round_stars(score, round_, play_style):
    return style.stars(score, most(round_, play_style))


def game_stars(score, play_style):
    return style.stars(score, game_most(play_style))


def _solved(result):
    return any(result["right"].values())


def solved_count(results):
    """Questions where at least one of you guessed right, once each."""
    return sum(1 for result in results if _solved(result))


def badges_earned(results):
    """The badges one finished round earns."""
    earned = set()
    # Full points on every question, from either player: in Rank It the
    # exact order, not only the top pick (owner, 2026-12-12).
    if results and all(any(result["full"].values()) for result in results):
        earned.add(PERFECT_ROUND)
    if any(any(result.get("exact", {}).values()) for result in results):
        earned.add(SPOT_ON)
    if any(result["round"] in (PREDICT, RANK) and result["difficulty"] == HARD
           and all(result["right"].get(slot) for slot in SLOTS) for result in results):
        earned.add(DEEP_CUT)
    return earned


def title(solved):
    return style.title_for(solved, TITLES)
