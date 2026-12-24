"""Same Wavelength (docs/EXPANSION_PLAN.md §5.2): both answer the same prompt
privately; a match scores for the pair. Team up only, ten prompts a game.

Live or in turns: each player moves through the ten at their own pace. A
prompt's answers show to a player once both have answered it, so two people
playing together see each reveal at once, and someone alone can answer all
ten in one visit and see the reveals later. Nothing typed is in what the
other is sent until both have answered that prompt.

A match is decided by the server: the same answer without case, accents,
punctuation, spaces or a leading a/an/the, or both among the prompt's
accepted ways of saying one thing. Close (a letter out, or one answer inside
the other) asks both "Count it?", and counts only if both say yes.

Answers stay in the state until the next game starts, a reset or the space
closing (forget_answers). Starting again never takes a reveal from someone
who hasn't looked: the finished game waits for them in `last`, and they see
the rest of it first. Pure functions."""

import random

from game.emoji import normalise

from . import ActionInvalid, as_source, new_seed
from . import play_style as ps

CHOOSING, PLAYING, ROUND_OVER = "choosing", "playing", "round_over"
MATCH, CLOSE, MISS = "match", "close", "miss"
PROMPTS, MAX_CHARS = 10, 60
SLOTS = ps.SLOTS
PERFECT, SEVEN = "all_ten", "seven_up"


def _singular(form):
    return form[:-1] if len(form) > 3 and form.endswith("s") and not form.endswith("ss") else form


def compare(first, second, groups=()):
    """MATCH, CLOSE or MISS for two typed answers."""
    a, b = normalise(first), normalise(second)
    if not a or not b:
        return MISS
    if a == b or _singular(a) == _singular(b):
        return MATCH
    for group in groups:
        forms = {normalise(form) for form in group}
        if (a in forms or _singular(a) in forms) and (b in forms or _singular(b) in forms):
            return MATCH
    words = [{_singular(normalise(word)) for word in text.split()} - {""} for text in (first, second)]
    if words[0] and words[1] and (words[0] <= words[1] or words[1] <= words[0]):
        return CLOSE  # "soup" and "pepper soup"; never "car" and "scarf".
    short = min((a, b), key=len)
    return CLOSE if len(short) >= ps.CLOSE_MIN_LENGTH - 1 and ps.one_edit(a, b) else MISS


class WavelengthGame:
    key = "wavelength"
    variants = {"wave"}
    shows_names = True
    uses_clock = False
    default_style = ps.TEAM
    KEPT = ("prompts", "answers", "verdicts", "votes", "seen", "phase", "team", "round_scores")
    titles = ("In Tune", "Two of a Kind", "One Brain")  # At play_style.TITLE_MILESTONES matches.
    badge_names = {PERFECT: "All ten", SEVEN: "Seven or more"}
    rules = [
        "You both get the same prompt. Type the first thing you think the other will say.",
        "Say the same thing and the two of you score. Ten prompts a game.",
        "Close, but not the same? It counts if you both agree.",
        "Play together, or answer all ten and see the matches later.",
    ]

    @staticmethod
    def solved_count(results):
        return sum(1 for result in results if result["matched"])

    @classmethod
    def badges_earned(cls, results):
        matches = cls.solved_count(results)
        return {badge for badge, needed in ((PERFECT, PROMPTS), (SEVEN, 7)) if matches >= needed}

    def start(self, cards, seed):
        return self._choosing(seed, [])

    @staticmethod
    def _choosing(seed, used):
        return {"seed": seed, "phase": CHOOSING, "style": ps.TEAM, "round": 1, "prompts": [], "answers": {},
                "verdicts": {}, "votes": {}, "seen": {slot: 0 for slot in SLOTS}, "used": used, "team": 0,
                "results": [], "round_scores": [], "last": None}

    @staticmethod
    def _to_look_through(state, slot):
        """The finished game this player hasn't seen to its end, or None."""
        last = state.get("last")
        return last if last and last["for"] == slot else None

    def apply(self, state, action, actor_slot, cards, payload=None, seed=None, now=None, present=None):
        payload, slot = payload or {}, str(actor_slot)
        seed = seed if seed is not None else new_seed()
        if action == "reset":
            return self._choosing(seed, state["used"])
        last = self._to_look_through(state, slot)
        if last and action == "next" and last["seen"][slot] < len(last["prompts"]):
            index = payload.get("prompt")
            if index != last["seen"][slot]:
                raise ActionInvalid("That prompt is over.")
            return dict(state, last=dict(last, seen={**last["seen"], slot: index + 1}))
        if last and action in ("next", "new_game"):  # They've seen how it ended.
            return dict(state, last=None)
        if (action == "start" and state["phase"] == CHOOSING) or (action == "new_game" and state["phase"] == ROUND_OVER):
            new = self._game(state, as_source(cards), seed)
            # The other person keeps the finished game until they've seen its end too.
            if state["phase"] != ROUND_OVER or not state["answers"]:
                return new
            return dict(new, last={"for": "2" if slot == "1" else "1", **{key: state[key] for key in self.KEPT}})
        # Once it's over, whoever finished second still looks through the reveals.
        if (state["phase"] == PLAYING and action in ("answer", "vote", "next")) or (
                state["phase"] == ROUND_OVER and action == "next"):
            index = payload.get("prompt")
            if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(state["prompts"]):
                raise ActionInvalid("That prompt is over.")
            return getattr(self, f"_{action}")(state, slot, index, payload)
        if action in ("start", "new_game", "answer", "vote", "next"):
            raise ActionInvalid("Not now.")
        raise ActionInvalid("Unknown action.")

    def _game(self, state, source, seed):
        rng = random.Random(seed)
        everything = {card["key"]: card for card in source.all()}
        used = [key for key in state["used"] if key in everything]
        fresh = sorted(key for key in everything if key not in used)
        if len(fresh) < PROMPTS:  # Every prompt has been played: start over.
            used, fresh = [], sorted(everything)
        picks = rng.sample(fresh, min(PROMPTS, len(fresh)))
        prompts = [{"key": key, "text": everything[key]["text"], "groups": everything[key]["groups"]} for key in picks]
        return dict(self._choosing(seed, used + picks), phase=PLAYING, prompts=prompts)

    @staticmethod
    def _mine(state, slot):
        """The first prompt this player hasn't answered, or None."""
        return next((i for i in range(len(state["prompts"])) if slot not in state["answers"].get(str(i), {})), None)

    def _answer(self, state, slot, index, payload):
        if index != self._mine(state, slot):
            raise ActionInvalid("You've already answered this one.")
        text = payload.get("text")
        if not isinstance(text, str) or not normalise(text) or len(text.strip()) > MAX_CHARS:
            raise ActionInvalid(f"Type an answer (up to {MAX_CHARS} characters).")
        given = dict(state["answers"].get(str(index), {}), **{slot: text.strip()})
        new = dict(state, answers={**state["answers"], str(index): given})
        if len(given) == 2:
            verdict = compare(given["1"], given["2"], state["prompts"][index]["groups"])
            new["verdicts"] = {**state["verdicts"], str(index): verdict}
        return self._maybe_over(new)

    def _vote(self, state, slot, index, payload):
        """"Count it?" on a close one. A yes can be taken back while the
        other hasn't said, so nobody is stuck waiting."""
        votes = state["votes"].get(str(index), {})
        taking_back = votes == {slot: True} and payload.get("count") is False
        if state["verdicts"].get(str(index)) != CLOSE or (slot in votes and not taking_back):
            raise ActionInvalid("There's nothing to agree on.")
        if not isinstance(payload.get("count"), bool):
            raise ActionInvalid("Count it, or not?")
        return self._maybe_over(dict(state, votes={**state["votes"], str(index): {**votes, slot: payload["count"]}}))

    def _next(self, state, slot, index, payload):
        if index != state["seen"][slot] or str(index) not in state["verdicts"]:
            raise ActionInvalid("That prompt is over.")
        if self._matched(state, index) is None and slot not in state["votes"].get(str(index), {}):
            raise ActionInvalid("Say if it counts first.")
        return self._maybe_over(dict(state, seen={**state["seen"], slot: index + 1}))

    @staticmethod
    def _matched(state, index):
        """True, False, or None while a close one waits for someone."""
        verdict, votes = state["verdicts"].get(str(index)), state["votes"].get(str(index), {})
        if verdict is None:
            return None
        if verdict == CLOSE:
            return False if False in votes.values() else True if len(votes) == 2 else None
        return verdict == MATCH

    def _maybe_over(self, state):
        if state["phase"] == ROUND_OVER:
            return state
        settled = [self._matched(state, i) for i in range(len(state["prompts"]))]
        team = sum(1 for matched in settled if matched)
        new = dict(state, team=team)
        # Over once everything is settled and someone has looked through it all.
        if None in settled or max(state["seen"].values()) < len(settled):
            return new
        results = [{"text": p["text"], "matched": m} for p, m in zip(state["prompts"], settled)]
        return dict(new, phase=ROUND_OVER, results=results, round_scores=[{"team": team}])

    def _prompt_view(self, state, index, mine, revealed):
        theirs = "2" if mine == "1" else "1"
        given = state["answers"].get(str(index), {})
        view = {"prompt": index, "text": state["prompts"][index]["text"]}
        if revealed:
            votes = state["votes"].get(str(index), {})
            view.update(my_answer=given.get(mine), partner_answer=given.get(theirs), verdict=state["verdicts"][str(index)],
                        matched=self._matched(state, index), my_vote=votes.get(mine), partner_voted=theirs in votes)
        return view

    def view(self, state, viewer_slot):
        mine = str(viewer_slot)
        theirs = "2" if mine == "1" else "1"
        last = self._to_look_through(state, mine)
        if last:
            return dict(self.view(dict(state, last=None, **{key: last[key] for key in self.KEPT}), viewer_slot), last_game=True)
        seen, total = state["seen"][mine], len(state["prompts"])
        view = {"phase": state["phase"], "total": total, "rules": self.rules, "max_chars": MAX_CHARS,
                "screen": "choose", "current": None, "results": None, "new_best": False, "news": None,
                # Only what this player has seen revealed: never a score that gives a later match away.
                "score": sum(1 for i in range(seen) if self._matched(state, i)),
                "partner_answered": sum(1 for given in state["answers"].values() if theirs in given)}
        if state["phase"] == CHOOSING:
            return view
        if seen < total and str(seen) in state["verdicts"]:
            view.update(screen="reveal", current=self._prompt_view(state, seen, mine, revealed=True))
        elif seen >= total and state["phase"] == ROUND_OVER:
            last = state["round_scores"][-1]
            view.update(screen="end", results=[self._prompt_view(state, i, mine, revealed=True) for i in range(total)]
                        if state["answers"] else [], stars=ps.stars(state["team"], total), score=state["team"],
                        new_best=bool(last.get("new_best")),
                        news={"badges": [self.badge_names[key] for key in last.get("new_badges", [])],
                              "title": last.get("new_title")} if last.get("new_badges") or last.get("new_title") else None)
        else:
            index = self._mine(state, mine)
            if index is not None:
                view.update(screen="answer", current=self._prompt_view(state, index, mine, revealed=False))
            else:
                open_vote = next((i for i in range(total) if state["verdicts"].get(str(i)) == CLOSE
                                  and self._matched(state, i) is None), None)
                view.update(screen="waiting", waiting_votes=seen >= total, open_vote=open_vote if seen >= total else None)
        return view

    @staticmethod
    def forget_answers(state):
        """What was typed goes; the score stays. A game in the middle goes
        back to its start screen, since its answers can't be compared."""
        if state["phase"] == PLAYING:
            return WavelengthGame._choosing(state["seed"], state["used"])
        return dict(state, answers={}, votes={}, last=None)

    def insert_card(self, state, card, seed):
        return state

    def refit(self, state, cards, seed, added=()):
        return state  # Every prompt suits every level.
