"""Emoji Decoder (owner, 2026-11-28): both players race to decode the same
emoji puzzle; the first correct guess scores (game.emoji has the points).

Rounds of 10 puzzles. Round 1 has 5 easy, 4 medium and 1 hard, and a
hint costs 1; every rematch has 5 medium and 5 hard, and a hint costs 2.
A correct answer always scores at least 1; giving up or running out of
the 3 tries scores 0. Reset goes back to round 1. No puzzle repeats until
the eligible bank runs out; a difficulty that runs short is filled from
the nearest one.

Secrets: the answer is never in what a player is sent until the puzzle is
over (someone solved it, or both have given up or run out of tries), and
a hint only ever reaches the player who asked for it. Typed guesses stay
with their player and go when the puzzle moves on."""

import random

from game import emoji

from . import ActionInvalid, as_source, new_seed

MAX_GUESS_CHARS = 100
GUESSING, OVER, FINISHED = "guessing", "over", "finished"
SLOTS = ("1", "2")
ORDER = [difficulty for difficulty, _ in emoji.DIFFICULTIES]  # Easiest first.


def _fresh_players():
    return {slot: {"tries": 0, "gave_up": False, "hint": None, "guesses": []} for slot in SLOTS}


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


def _public(card):
    """What both players may see of a puzzle while it's being guessed."""
    return {"key": card["key"], "emoji": card["emoji"], "category": card["category"],
            "difficulty": card["difficulty"]}


class EmojiRaceGame:
    key = "emoji_race"
    variants = {emoji.MODE}
    shows_names = True

    def start(self, cards, seed, round_number=1, used=(), scores=None):
        rng = random.Random(seed)
        source = as_source(cards)
        picks, used = pick_round(source, round_number, list(used), rng)
        state = {
            "seed": seed,
            "round": round_number,
            "puzzles": picks,
            # Kept so a puzzle no longer allowed can be replaced by one like it.
            "difficulties": {key: source.get(key)["difficulty"] for key in picks},
            "index": 0,
            "used": used,
            "scores": scores or {slot: 0 for slot in SLOTS},
            "results": [],  # Each puzzle of this round once it's over, for the round's end.
        }
        return self._on_puzzle(state, cards, 0)

    def _on_puzzle(self, state, cards, index):
        source = as_source(cards)
        new = dict(state, index=index, players=_fresh_players(), outcome=None)
        if index >= len(state["puzzles"]):
            return dict(new, phase=FINISHED, current=None)
        card = source.get(state["puzzles"][index])
        if card is None:  # Removed since the round was picked: skip it.
            return self._on_puzzle(state, cards, index + 1)
        return dict(new, phase=GUESSING, current=_public(card))

    def apply(self, state, action, actor_slot, cards, payload=None, seed=None):
        payload = payload or {}
        slot = str(actor_slot)
        if action == "reset":
            return self.start(cards, seed if seed is not None else new_seed(), used=state.get("used", []))
        if action == "rematch":
            if state["phase"] != FINISHED:
                raise ActionInvalid("Finish this round first.")
            return self.start(cards, seed if seed is not None else new_seed(), round_number=state["round"] + 1,
                              used=state["used"])
        if action == "next":
            if state["phase"] != OVER:
                raise ActionInvalid("This puzzle isn't over yet.")
            return self._on_puzzle(state, cards, state["index"] + 1)
        if action not in ("guess", "hint", "give_up"):
            raise ActionInvalid("Unknown action.")
        if state["phase"] != GUESSING or not state["current"] or payload.get("card") != state["current"]["key"]:
            raise ActionInvalid("That puzzle is over.")
        card = as_source(cards).get(state["current"]["key"])
        if card is None:
            raise ActionInvalid("That puzzle is over.")
        me = state["players"][slot]
        if me["gave_up"] or me["tries"] >= emoji.TRIES:
            raise ActionInvalid("You're out of tries for this puzzle.")
        players = {key: dict(value) for key, value in state["players"].items()}
        mine = players[slot]
        if action == "hint":
            if mine["hint"] is not None:
                raise ActionInvalid("You already have the hint.")
            mine["hint"] = card["hint"]
            return dict(state, players=players)
        if action == "give_up":
            mine["gave_up"] = True
            return self._maybe_over(dict(state, players=players), card)
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_GUESS_CHARS:
            raise ActionInvalid("Type a guess (up to 100 characters).")
        mine["tries"] += 1
        mine["guesses"] = [*mine["guesses"], text.strip()]
        if emoji.normalise(text) in emoji.accepted(card["answer"], card["alternatives"]):
            points = emoji.points(card["difficulty"], state["round"], mine["hint"] is not None)
            scores = dict(state["scores"], **{slot: state["scores"][slot] + points})
            return self._over(dict(state, players=players, scores=scores), card, winner=slot, points=points)
        return self._maybe_over(dict(state, players=players), card)

    def _maybe_over(self, state, card):
        done = all(p["gave_up"] or p["tries"] >= emoji.TRIES for p in state["players"].values())
        return self._over(state, card, winner=None, points=0) if done else state

    def _over(self, state, card, winner, points):
        outcome = {"winner": winner, "points": points, "answer": card["answer"]}
        result = {"emoji": card["emoji"], "answer": card["answer"], "winner": winner, "points": points}
        return dict(state, phase=OVER, outcome=outcome, results=[*state["results"], result])

    def view(self, state, viewer_slot):
        """What one player may see: never the answer before the puzzle is
        over, never the other player's hint or guesses."""
        mine, theirs = str(viewer_slot), str(3 - viewer_slot)
        me, them = state["players"][mine], state["players"][theirs]
        view = {
            "phase": state["phase"],
            "round": state["round"],
            "number": min(state["index"] + 1, len(state["puzzles"])),
            "total": len(state["puzzles"]),
            "current": state["current"],
            "hint_cost": emoji.hint_cost(state["round"]),
            "points": emoji.POINTS[state["current"]["difficulty"]] if state["current"] else None,
            "my_score": state["scores"][mine],
            "partner_score": state["scores"][theirs],
            "tries_left": emoji.TRIES - me["tries"],
            "gave_up": me["gave_up"],
            "hint": me["hint"],
            "my_guesses": me["guesses"],
            "partner_tries_left": emoji.TRIES - them["tries"],
            "partner_gave_up": them["gave_up"],
            "outcome": None,
            "results": None,
        }
        if state["outcome"] is not None:
            outcome = state["outcome"]
            view["outcome"] = {"answer": outcome["answer"], "points": outcome["points"],
                               "winner": None if outcome["winner"] is None else
                               ("you" if outcome["winner"] == mine else "partner")}
        if state["phase"] == FINISHED:
            view["results"] = [dict(result, winner=None if result["winner"] is None else
                                    ("you" if result["winner"] == mine else "partner"))
                               for result in state["results"]]
        return view

    @staticmethod
    def forget_answers(state):
        """Typed guesses go (switching games, the space closing); tries,
        hints asked for and scores stay."""
        players = {slot: dict(player, guesses=[]) for slot, player in state["players"].items()}
        return dict(state, players=players)

    def insert_card(self, state, card, seed):
        return state  # Custom questions never join Emoji Decoder.

    def refit(self, state, cards, seed, added=()):
        """"Keep it sweet" changed: puzzles no longer allowed leave the rest
        of the round (unused ones of the same difficulty take their place),
        and the one on screen is replaced at once."""
        source = as_source(cards)
        allowed = {card["key"] for card in source.all()}
        rng = random.Random(seed)
        puzzles, used = list(state["puzzles"]), list(state["used"])
        difficulties = dict(state["difficulties"])
        upcoming = range(state["index"] + (0 if state["phase"] == GUESSING else 1), len(puzzles))
        for position in upcoming:
            key = puzzles[position]
            if key in allowed:
                continue
            spare = sorted(k for k in allowed if k not in used and k not in puzzles)
            same = [k for k in spare if source.get(k)["difficulty"] == difficulties.get(key)] or spare
            rng.shuffle(same)
            if same:
                puzzles[position] = same[0]
                used.append(same[0])
                difficulties[same[0]] = source.get(same[0])["difficulty"]
            else:
                puzzles[position] = None
        new = dict(state, puzzles=[key for key in puzzles if key is not None], used=used, difficulties=difficulties)
        if state["phase"] == GUESSING and state["current"] and state["current"]["key"] not in allowed:
            return self._on_puzzle(new, cards, state["index"])
        return new
