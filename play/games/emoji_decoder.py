"""Emoji Decoder (owner, 2026-11-28): both players decode the same emoji
puzzle, in Race or Team up (play.games.guess_together has the rules of
play; play.games.play_style the scoring). Race is the default.

This module supplies what is Emoji Decoder's own: its rounds (round 1 has
5 easy, 4 medium and 1 hard, every later round 5 medium and 5 hard,
easiest first; no puzzle repeats until the eligible bank runs out, and a
difficulty that runs short is filled from the nearest one), how a guess
is checked (game.emoji.normalise; "So close!" is one letter off), the
points (easy 2, medium 3, hard 4), the timer (45, 60 and 75 seconds),
the hint's cost (1 in round 1, then 2) and the tries (3 each in Race, 5
between them in Team up). Both see the emoji, the category, the
difficulty and the answer's word count; never the answer."""

from game import emoji

from . import as_source
from . import play_style as ps
from .guess_together import CLOSE, CORRECT, WRONG, GuessTogetherGame

ORDER = [difficulty for difficulty, _ in emoji.DIFFICULTIES]  # Easiest first.


def _nearest(difficulty):
    """The other difficulties, nearest first (a tie goes to the harder)."""
    rank = ORDER.index(difficulty)
    return sorted((d for d in ORDER if d != difficulty), key=lambda d: (abs(ORDER.index(d) - rank), -ORDER.index(d)))


def pick_round(cards, number, used, rng):
    """(the round's puzzle keys, easiest first, and the updated "used" list).
    Unused puzzles first; once the eligible bank runs out, it starts over."""
    by_difficulty = {d: [] for d in ORDER}
    for card in as_source(cards).all():
        by_difficulty[card["difficulty"]].append(card["key"])
    for keys in by_difficulty.values():
        keys.sort()
        rng.shuffle(keys)
    used = [key for key in used if any(key in keys for keys in by_difficulty.values())]
    eligible = sum(len(keys) for keys in by_difficulty.values())
    picks = []
    for difficulty, wanted in emoji.round_plan(number).items():
        for _ in range(wanted):
            if len(picks) >= eligible:
                break
            if len(set(used) | set(picks)) >= eligible:
                used = []  # Every eligible puzzle has been played: start over.
            for source in (difficulty, *_nearest(difficulty)):
                fresh = [key for key in by_difficulty[source] if key not in used and key not in picks]
                if fresh:
                    picks.append(fresh[0])
                    break
    rank = {key: ORDER.index(d) for d, keys in by_difficulty.items() for key in keys}
    picks.sort(key=lambda key: rank[key])  # Easiest first; random within a difficulty.
    return picks, used + picks



class EmojiDecoderGame(GuessTogetherGame):
    key = "emoji_decoder"
    variants = {emoji.MODE}
    default_style = ps.RACE
    # The scoreboard (owner, 2026-12-03): titles at play_style.TITLE_MILESTONES
    # puzzles solved, and the kind of puzzle the "Hard, no hint" badge needs.
    titles = ("Emoji Rookies", "Code Crackers", "Decoder Legends")
    hardest_kind = emoji.HARD
    tries = {ps.RACE: emoji.RACE_TRIES, ps.TEAM: emoji.TEAM_TRIES}
    # "How to play", for each style (owner's wording, 2026-11-28; the bet
    # round's line a draft for the owner's wording, 2026-12-13).
    rules = {
        ps.RACE: [
            "You both get the same emoji. Type what it means before time runs out.",
            "First right gets full points, second right gets half.",
            '3 tries each. Hints cost points. "So close!" doesn\'t use a try.',
            "The last puzzle of each round is worth double.",
            "Round 3: you each have 10 hearts. In a 5-second look, bet up to 3 on cracking it.",
        ],
        ps.TEAM: [
            "Solve each emoji together before time runs out.",
            "Either of you can type. You share 5 tries and one hint.",
            'Hints cost points. "So close!" doesn\'t use a try.',
            "The last puzzle is worth double. Beat your best round!",
            "Round 3: you share 10 hearts. In a 5-second look, bet up to 3 on cracking it.",
        ],
    }

    def pick_round(self, cards, number, used, rng):
        return pick_round(cards, number, used, rng)

    def check(self, card, text):
        guess = emoji.normalise(text)
        if not guess:
            return None
        forms = emoji.accepted(card["answer"], card["alternatives"])
        if guess in forms:
            return CORRECT
        return CLOSE if ps.is_close(guess, forms) else WRONG

    def points(self, card):
        return emoji.POINTS[card["difficulty"]]

    def seconds(self, card):
        return emoji.SECONDS[card["difficulty"]]

    def hint_cost(self, round_number):
        return emoji.hint_cost(round_number)

    def kind(self, card):
        return card["difficulty"]

    def public(self, card):
        return {"key": card["key"], "emoji": card["emoji"], "category": card["category"],
                "difficulty": card["difficulty"], "words": emoji.words(card["answer"])}
