"""Two Truths and a Lie (docs/EXPANSION_PLAN.md §5.3): each player writes
three things about themselves and marks the lie; the other picks it. Race
only, three rounds, a point for each lie caught.

Live or in turns: each player moves at their own pace, and may write all
their rounds in one visit. A player's three reach the other only once they
are sent, and which one is the lie only once the other has picked. Either
can hide a line they don't want to see, for themselves.

What was written stays in the state until the next game starts, a reset or
the space closing (forget_answers); whoever hasn't seen the end of a
finished game still gets it first (`last`). Pure functions."""

from game.emoji import normalise

from . import ActionInvalid, new_seed
from . import play_style as ps

CHOOSING, PLAYING, ROUND_OVER = "choosing", "playing", "round_over"
ROUNDS, LINES, MAX_CHARS = 3, 3, 100
SLOTS = ps.SLOTS
SHARP, POKER = "sharp_eye", "poker_face"


def _other(slot):
    return "2" if slot == "1" else "1"


class TwoTruthsGame:
    key = "two_truths"
    variants = {"truths"}
    shows_names = True
    uses_clock = False
    default_style = ps.RACE
    titles = ("Lie Spotters", "Straight Talkers", "Open Books")
    badge_names = {SHARP: "Caught all three", POKER: "Fooled them three times"}
    rules = [
        "Write three things about yourself. Two are true, one is a lie.",
        "Tap the lie so we know. The other person sees it only after they've guessed.",
        "Catch their lie to score. Three rounds, and the stories behind the true ones are the best part.",
        "Play together, or write yours now and guess later.",
    ]

    @staticmethod
    def solved_count(results):
        return sum(1 for result in results if result["caught"])

    @classmethod
    def badges_earned(cls, results):
        """Space badges, whoever earned them: every lie of one player caught,
        or none of them."""
        earned = set()
        for slot in SLOTS:
            mine = [result["caught"] for result in results if result["guesser"] == slot]
            if len(mine) == ROUNDS:
                earned |= {SHARP} if all(mine) else {POKER} if not any(mine) else set()
        return earned

    def start(self, cards, seed):
        return self._choosing(seed)

    @staticmethod
    def _choosing(seed):
        return {"seed": seed, "phase": CHOOSING, "style": ps.RACE, "round": 1, "sets": {s: [] for s in SLOTS},
                "picks": {s: [] for s in SLOTS}, "seen": {s: 0 for s in SLOTS}, "hidden": {s: [] for s in SLOTS},
                "scores": {s: 0 for s in SLOTS}, "totals": {s: 0 for s in SLOTS}, "results": [], "round_scores": [],
                "last": None}

    def apply(self, state, action, actor_slot, cards=None, payload=None, seed=None, now=None, present=None):
        payload, slot = payload or {}, str(actor_slot)
        seed = seed if seed is not None else new_seed()
        if action == "reset":
            return self._choosing(seed)
        last = self._to_look_through(state, slot)
        if last and action == "next" and last["seen"][slot] < ROUNDS:
            return dict(state, last=self._next(last, slot, payload))
        if last and action in ("next", "new_game"):  # They've seen how it ended.
            return dict(state, last=None)
        if (action == "start" and state["phase"] == CHOOSING) or (action == "new_game" and state["phase"] == ROUND_OVER):
            new = dict(self._choosing(seed), phase=PLAYING)
            # The other person keeps the finished game until they've seen its end too.
            if state["phase"] != ROUND_OVER or not state["sets"]["1"]:
                return new
            return dict(new, last={"for": _other(slot), **{key: value for key, value in state.items() if key != "last"}})
        # Once it's over, whoever finished second still sees their last reveal.
        if (state["phase"] == PLAYING and action in ("write", "guess", "next", "hide")) or (
                state["phase"] == ROUND_OVER and action == "next"):
            return getattr(self, f"_{action}")(state, slot, payload)
        if action in ("start", "new_game", "write", "guess", "next", "hide"):
            raise ActionInvalid("Not now.")
        raise ActionInvalid("Unknown action.")

    @staticmethod
    def _to_look_through(state, slot):
        """The finished game this player hasn't seen to its end, or None."""
        last = state.get("last")
        return last if last and last["for"] == slot else None

    def _write(self, state, slot, payload):
        mine = state["sets"][slot]
        if len(mine) >= ROUNDS or payload.get("round") != len(mine):
            raise ActionInvalid("You've already sent this round's.")
        lines, lie = payload.get("lines"), payload.get("lie")
        if (not isinstance(lines, list) or len(lines) != LINES or any(not isinstance(x, str) for x in lines)
                or any(not normalise(x) or len(x.strip()) > MAX_CHARS for x in lines)):
            raise ActionInvalid(f"Write all three (up to {MAX_CHARS} characters each).")
        if len({normalise(x) for x in lines}) < LINES:
            raise ActionInvalid("Write three different things.")
        if isinstance(lie, bool) or not isinstance(lie, int) or not 0 <= lie < LINES:
            raise ActionInvalid("Tap the one that's a lie.")
        sent = [*mine, {"lines": [x.strip() for x in lines], "lie": lie}]
        return dict(state, sets={**state["sets"], slot: sent})

    def _facing(self, state, slot, payload):
        """The round this player is guessing: the first of theirs not picked."""
        number = len(state["picks"][slot])
        if payload.get("round") != number or number >= len(state["sets"][_other(slot)]):
            raise ActionInvalid("That round is over.")
        return number

    def _guess(self, state, slot, payload):
        number = self._facing(state, slot, payload)
        pick = payload.get("pick")
        if isinstance(pick, bool) or not isinstance(pick, int) or not 0 <= pick < LINES:
            raise ActionInvalid("Pick one of the three.")
        caught = state["sets"][_other(slot)][number]["lie"] == pick
        totals = dict(state["totals"], **{slot: state["totals"][slot] + int(caught)})
        new = dict(state, picks={**state["picks"], slot: [*state["picks"][slot], pick]}, totals=totals, scores=totals,
                   results=[*state["results"], {"guesser": slot, "round": number, "caught": caught}])
        # The last guess ends it: nobody waits on the other's Next.
        if all(len(new["picks"][s]) == ROUNDS for s in SLOTS):
            return dict(new, phase=ROUND_OVER, round=ROUNDS, round_scores=[{"scores": new["scores"]}])
        return new

    def _hide(self, state, slot, payload):
        number = self._facing(state, slot, payload)
        line = payload.get("line")
        if isinstance(line, bool) or not isinstance(line, int) or not 0 <= line < LINES:
            raise ActionInvalid("Pick one of the three.")
        spot = [number, line]
        hidden = state["hidden"][slot]
        return state if spot in hidden else dict(state, hidden={**state["hidden"], slot: [*hidden, spot]})

    def _next(self, state, slot, payload):
        seen = state["seen"][slot]
        if payload.get("round") != seen or seen >= len(state["picks"][slot]):
            raise ActionInvalid("That round is over.")
        return dict(state, seen={**state["seen"], slot: seen + 1})

    def _set_view(self, state, slot, number, revealed):
        theirs = state["sets"][_other(slot)][number]
        lines = ["" if [number, i] in state["hidden"][slot] else line for i, line in enumerate(theirs["lines"])]
        view = {"round": number, "lines": lines}
        if revealed:
            pick = state["picks"][slot][number]
            view.update(lie=theirs["lie"], pick=pick, caught=pick == theirs["lie"])
        return view

    def view(self, state, viewer_slot):
        mine = str(viewer_slot)
        theirs = _other(mine)
        last = self._to_look_through(state, mine)
        if last:
            return dict(self.view(last, viewer_slot), last_game=True)
        written, guessed, seen = len(state["sets"][mine]), len(state["picks"][mine]), state["seen"][mine]
        # Their score as far as this player has seen the game: my own catches, and how mine did.
        view = {"phase": state["phase"], "rounds": ROUNDS, "rules": self.rules, "max_chars": MAX_CHARS,
                "screen": "choose", "number": 1, "current": None, "my_score": state["totals"][mine],
                "partner_score": state["totals"][theirs], "partner_sent": len(state["sets"][theirs]) > guessed,
                "can_write_ahead": False, "written": written, "results": None, "winner": None, "news": None}
        if state["phase"] == CHOOSING:
            return view
        if state["phase"] == ROUND_OVER and seen >= ROUNDS:
            last, lead = state["round_scores"][-1], ps.leader(state["totals"])
            view.update(screen="end", winner=ps.relative(lead, viewer_slot) or "tie", number=ROUNDS,
                        results=self._how_mine_did(state, mine),
                        news={"badges": [self.badge_names[key] for key in last.get("new_badges", [])],
                              "title": last.get("new_title")} if last.get("new_badges") or last.get("new_title") else None)
        elif seen < guessed:
            view.update(screen="reveal", number=seen + 1, current=self._set_view(state, mine, seen, revealed=True))
        elif written <= guessed and written < ROUNDS:
            view.update(screen="write", number=written + 1)
        elif guessed < len(state["sets"][theirs]):
            view.update(screen="guess", number=guessed + 1, current=self._set_view(state, mine, guessed, revealed=False))
        else:
            view.update(screen="waiting", number=min(guessed + 1, ROUNDS), can_write_ahead=written < ROUNDS)
        return view

    @staticmethod
    def _how_mine_did(state, mine):
        """My lies and whether they were caught, for the end screen."""
        theirs = _other(mine)
        return [{"lie": sent["lines"][sent["lie"]], "caught": state["picks"][theirs][n] == sent["lie"]}
                for n, sent in enumerate(state["sets"][mine]) if n < len(state["picks"][theirs])]

    @staticmethod
    def forget_answers(state):
        if state["phase"] == PLAYING:
            return TwoTruthsGame._choosing(state["seed"])
        return dict(state, sets={s: [] for s in SLOTS}, picks={s: [] for s in SLOTS}, hidden={s: [] for s in SLOTS},
                    last=None)

    def insert_card(self, state, card, seed):
        return state

    def refit(self, state, cards, seed, added=()):
        return state
