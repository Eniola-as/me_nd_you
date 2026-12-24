"""Ayo, the Yoruba seed game (mancala), for two at their own pace: no
typing, and each move can wait for days (2026-12-24).

Twelve pits, four seeds in each; six pits are yours. Take every seed from
one of your pits and sow them one by one, round the board. If your last
seed makes two or three in one of the other player's pits, you win those
seeds, and those in the pits just before it that also hold two or three.
Most seeds wins; with 48 on the board, 25 is enough.

The usual fine print (the rules played as Ayò and Oware): the pit you
sowed from is skipped on a long sow; you must leave the other player a seed
to move if you can; a move that would take everything they have takes
nothing. When nobody can move, or QUIET_MOVES go by with nothing won, each
keeps the seeds on their own side.

Pits 0 to 5 are slot 1's and 6 to 11 slot 2's, each player's from their own
left to right; sowing goes up the numbers. Nothing here is secret: both see
the same board. Pure functions."""

import random

from . import ActionInvalid, new_seed
from . import play_style as ps

CHOOSING, PLAYING, ROUND_OVER = "choosing", "playing", "round_over"
SIDE, SEEDS, TO_WIN, QUIET_MOVES = 6, 4, 25, 16
SLOTS = ps.SLOTS
WIDE, CLOSE_ONE = "big_harvest", "photo_finish"


def _other(slot):
    return "2" if slot == "1" else "1"


def _side(slot):
    return range(0, SIDE) if slot == "1" else range(SIDE, 2 * SIDE)


def sow(pits, pit):
    """(the board after sowing from this pit, the pits sown in order)."""
    board, seeds, path, at = list(pits), pits[pit], [], pit
    board[pit] = 0
    while seeds:
        at = (at + 1) % len(board)
        if at == pit:
            continue  # The pit it came from stays empty.
        board[at] += 1
        path.append(at)
        seeds -= 1
    return board, path


def move(pits, slot, pit):
    """(the board, the seeds won, the pits sown, the pits won) for one move."""
    board, path = sow(pits, pit)
    theirs = set(_side(_other(slot)))
    won, at = [], path[-1]
    while at in theirs and board[at] in (2, 3):
        won.append(at)
        at -= 1
    if won and sum(board[i] for i in theirs) == sum(board[i] for i in won):
        won = []  # Never everything they have.
    gain = sum(board[i] for i in won)
    for i in won:
        board[i] = 0
    return board, gain, path, won


def moves(pits, slot):
    """The pits this player may sow from: those that leave the other a seed,
    when they have none and there is such a move."""
    mine = [pit for pit in _side(slot) if pits[pit]]
    if any(pits[pit] for pit in _side(_other(slot))):
        return mine
    return [pit for pit in mine if any(at in _side(_other(slot)) for at in sow(pits, pit)[1])]


class AyoGame:
    key = "ayo"
    variants = {"ayo"}
    shows_names = True
    uses_clock = False
    turns = True  # Whoever isn't waiting has a move to make (play.services._notify_own_pace).
    default_style = ps.RACE
    titles = ("Seed Sowers", "Quick Hands", "Ayo Elders")
    badge_names = {WIDE: "A harvest of 30 or more", CLOSE_ONE: "Won by three seeds or fewer"}
    rules = [
        "The six holes at the bottom are yours. Tap one to pick up its seeds and sow them one by one, going round to the right.",
        "If your last seed makes 2 or 3 in one of their holes, you win those seeds, and the holes just before it that also have 2 or 3.",
        "You can't leave them with nothing to play if there's another move, and you can't take everything they have.",
        "Most seeds wins: 25 is enough. Play together, or make a move whenever you like.",
    ]

    @staticmethod
    def solved_count(results):
        return len(results)  # Games finished.

    @staticmethod
    def badges_earned(results):
        score = results[-1]["seeds"] if results else {}
        gap = abs(score.get("1", 0) - score.get("2", 0))
        return ({WIDE} if max(score.values(), default=0) >= 30 else set()) | ({CLOSE_ONE} if 0 < gap <= 3 else set())

    def start(self, cards, seed):
        return self._choosing(seed)

    @staticmethod
    def _choosing(seed):
        return {"seed": seed, "phase": CHOOSING, "style": ps.RACE, "round": 1, "pits": [SEEDS] * (2 * SIDE),
                "won": {s: 0 for s in SLOTS}, "turn": None, "first": None, "quiet": 0, "last": None,
                "finished": None,  # {slot, game}: the last game, for whoever hasn't said they've seen its end.
                "scores": {s: 0 for s in SLOTS}, "totals": {s: 0 for s in SLOTS}, "results": [], "round_scores": []}

    def apply(self, state, action, actor_slot, cards=None, payload=None, seed=None, now=None, present=None):
        payload, slot = payload or {}, str(actor_slot)
        seed = seed if seed is not None else new_seed()
        if action == "reset":
            return self._choosing(seed)
        if state.get("finished") and state["finished"]["slot"] == slot and action in ("next", "new_game"):
            return dict(state, finished=None)
        if (action == "start" and state["phase"] == CHOOSING) or (action == "new_game" and state["phase"] == ROUND_OVER):
            # A coin toss, then whoever went second goes first.
            first = _other(state["first"]) if state["first"] else random.Random(seed).choice(SLOTS)
            new = dict(self._choosing(seed), phase=PLAYING, turn=first, first=first)
            if action == "new_game":  # The other still gets to see how the last one ended.
                new["finished"] = {"slot": _other(slot), "game": {k: v for k, v in state.items() if k != "finished"}}
            return new
        if action == "give_up" and state["phase"] == PLAYING:
            # The rest of the seeds go to the other player.
            won = dict(state["won"], **{_other(slot): state["won"][_other(slot)] + sum(state["pits"])})
            return self._over(dict(state, won=won, pits=[0] * (2 * SIDE), last=None))
        if action == "sow" and state["phase"] == PLAYING:
            return self._sow(state, slot, payload.get("pit"))
        if action in ("start", "new_game", "sow", "give_up", "next"):
            raise ActionInvalid("Not now.")
        raise ActionInvalid("Unknown action.")

    def _sow(self, state, slot, place):
        if state["turn"] != slot:
            raise ActionInvalid("It isn't your turn yet.")
        if isinstance(place, bool) or not isinstance(place, int) or not 0 <= place < SIDE:
            raise ActionInvalid("Pick one of your holes.")
        pit = _side(slot)[place]
        if not state["pits"][pit]:
            raise ActionInvalid("That hole is empty.")
        if pit not in moves(state["pits"], slot):
            raise ActionInvalid("That would leave them nothing to play. Pick another hole.")
        pits, gain, path, taken = move(state["pits"], slot, pit)
        won = dict(state["won"], **{slot: state["won"][slot] + gain})
        new = dict(state, pits=pits, won=won, turn=_other(slot), quiet=0 if gain else state["quiet"] + 1,
                   last={"slot": slot, "pit": pit, "path": path, "taken": taken, "gain": gain,
                         "amounts": [sow(state["pits"], pit)[0][i] for i in taken]})  # What each held, to say why.
        if max(won.values()) >= TO_WIN:
            return self._over(new)
        if new["quiet"] >= QUIET_MOVES or not moves(pits, new["turn"]):
            kept = {s: won[s] + sum(pits[i] for i in _side(s)) for s in SLOTS}
            return self._over(dict(new, won=kept, pits=[0] * (2 * SIDE)))
        return new

    @staticmethod
    def _over(state):
        return dict(state, phase=ROUND_OVER, turn=None, round=ps.ROUNDS_PER_GAME, scores=state["won"], totals=state["won"],
                    results=[{"seeds": state["won"]}], round_scores=[{"scores": state["won"]}])

    def view(self, state, viewer_slot):
        mine = str(viewer_slot)
        theirs = _other(mine)
        finished = state.get("finished")
        if finished and finished["slot"] == mine:
            return dict(self.view(finished["game"], viewer_slot), last_game=True)
        offset = _side(mine)[0]

        def place(pit):  # 0 to 5 mine, 6 to 11 theirs, for whoever is looking.
            return (pit - offset) % (2 * SIDE)

        last = state["last"]
        my_turn = state["phase"] == PLAYING and state["turn"] == mine
        view = {"phase": state["phase"], "rules": self.rules, "screen": "choose", "current": None, "news": None,
                "pits": [state["pits"][(offset + i) % (2 * SIDE)] for i in range(2 * SIDE)],
                "my_score": state["won"][mine], "partner_score": state["won"][theirs], "winner": None,
                "playable": [place(pit) for pit in moves(state["pits"], mine)] if my_turn else [],
                "last": last and {"by_you": last["slot"] == mine, "pit": place(last["pit"]), "gain": last["gain"],
                                  "amounts": last.get("amounts", []), "path": [place(pit) for pit in last["path"]],
                                  "taken": [place(pit) for pit in last["taken"]]}}
        if state["phase"] == PLAYING:
            view["screen"] = "play" if my_turn else "waiting"
        elif state["phase"] == ROUND_OVER:
            end = state["round_scores"][-1]
            view.update(screen="end", winner=ps.relative(ps.leader(state["won"]), viewer_slot) or "tie",
                        news={"badges": [self.badge_names[key] for key in end.get("new_badges", [])],
                              "title": end.get("new_title")} if end.get("new_badges") or end.get("new_title") else None)
        return view

    @staticmethod
    def forget_answers(state):
        return state  # Seeds, not answers.

    def insert_card(self, state, card, seed):
        return state

    def refit(self, state, cards, seed, added=()):
        return state
