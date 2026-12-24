"""Who Knows Who Best (docs/WHO_KNOWS_PLAN.md): three rounds of 10
questions, always About me, then Rank It, then Predict My Answer, in Race
or Team up (Team up by default; owner, 2026-12-11). The scoring is
play.games.who_knows_scoring's; this is the state machine around it.

Phases: the start screen ("choosing": the style step, shared with Guess
Together through play_style.pick_style), then for each question
"answering" until every submission it needs is in, a "reveal", and
"round_over" after the last one. No timer: you can answer while the other
is away, and the reveal waits for them. Either player's Next moves on from
a reveal; the last one stays visible to both ("previous") on the next
question, so the one who wasn't there still sees it.

About me is the spotlight: one subject per question, taking turns from a
first subject picked from the game's seed; the subject sends their own
answer, the other a guess. Predict and Rank It are both at once: each
sends their own answer (or order) and a prediction of the other's.

Round 3 is the bet round (play.games.bet; owner, 2026-12-13): with the
answer and the prediction each player sends 0 to 3 of their own 10 hearts
("hearts"; none sent is 0). They are spent when the question is scored,
so a bet that never settles (a switch drops it) costs nothing. A right
prediction scores its points plus the hearts, a wrong one loses them, and
the round's score never drops below 0: each player's in Race, the shared
one in Team up. Results keep the question's points apart from the hearts.

Playing at different times ("ahead"): someone who has sent theirs can carry
on with the round's next questions instead of waiting. Those submissions
wait in the state, hidden like any other, and go in when the game reaches
their question, so the other player can then play the whole round in one
visit. Daily-answer questions are left for their turn.

Nothing a player sends is in what the other is sent until the question's
reveal, and a question is scored once, when its last submission comes in:
a second submission from the same player is refused, not counted. Answers
and guesses are kept in the state only until the game moves past them
(the next round, a reset, a switch, the space closing: forget_answers).

Questions from saved Daily answers (§6; which answers may be used is
play.who_knows_daily's): cards of round "daily", each with its author.
In Round 1 they come in pairs, one about each of you, at most two pairs,
each in place of a medium question about its author, and none unless both
of you have one. Only the other guesses, by typing. A guess that matches
the answer after normalising is settled at once; otherwise both see the
answer and the guess ("judging") and only the person it's about taps Got
it or Not quite, once. The question stays open until they do. The
answer's copy is in the state only while its question is played and its
round's results are kept."""

import random

from game.who_knows import ABOUT, PREDICT, RANK, ROUND_KEYS, ROUND_MIX, ROUNDS

from . import ActionInvalid, as_source, new_seed
from . import bet
from . import play_style as ps
from . import who_knows_scoring as wk
from .emoji_decoder import _nearest

CHOOSING, ANSWERING, JUDGING, REVEAL, ROUND_OVER = "choosing", "answering", "judging", "reveal", "round_over"
DAILY = "daily"  # A card from a saved Daily answer (play.who_knows_daily).
DAILY_PAIRS = 2
GUESS_MOST = 100  # Characters in a typed guess.
SLOTS = ps.SLOTS
ORDER = ["easy", "medium", "hard"]  # Easiest first.
ROUND_NAMES = dict(ROUNDS)
NEEDS = {ABOUT: None, PREDICT: ("answer", "prediction"), RANK: ("order", "prediction")}  # About me: by role.


def _zeros():
    return {slot: 0 for slot in SLOTS}


def pick_round(cards, round_type, used, rng):
    """(this round's question keys, easiest first, and the updated "used"
    list). Only this round type's questions; unused ones first; once they
    have all been played they start over; a difficulty that runs short is
    filled from the nearest one."""
    by_difficulty = {d: [] for d in ORDER}
    for card in as_source(cards).all():
        if card["round"] == round_type and card["difficulty"] in by_difficulty:
            by_difficulty[card["difficulty"]].append(card["key"])
    for keys in by_difficulty.values():
        keys.sort()
        rng.shuffle(keys)
    pool = {key for keys in by_difficulty.values() for key in keys}
    others = [key for key in used if key not in pool]
    here = [key for key in used if key in pool]
    picks = []
    for difficulty, wanted in ROUND_MIX[round_type].items():
        for _ in range(wanted):
            if len(picks) >= len(pool):
                break
            if len(set(here) | set(picks)) >= len(pool):
                here = []  # Every question of this round type has been played: start over.
            for source in (difficulty, *_nearest(difficulty)):
                fresh = [key for key in by_difficulty[source] if key not in here and key not in picks]
                if fresh:
                    picks.append(fresh[0])
                    break
    rank = {key: ORDER.index(d) for d, keys in by_difficulty.items() for key in keys}
    picks.sort(key=lambda key: rank[key])  # Easiest first; random within a difficulty.
    return picks, others + here + picks


def place_daily(source, picks, subjects, used, rng):
    """Round 1's picks with up to DAILY_PAIRS pairs of Daily-answer
    questions, each in place of a medium question about its author; unused
    ones first. None unless both have one. Returns (picks, used)."""
    cards = {card["key"]: card for card in source.all()}
    by_author = {slot: [] for slot in SLOTS}
    for key, card in sorted(cards.items()):
        if card["round"] == DAILY and card.get("author") in by_author:
            by_author[card["author"]].append(key)
    medium = {slot: [i for i, (key, subject) in enumerate(zip(picks, subjects))
                     if subject == slot and cards.get(key, {}).get("difficulty") == wk.DAILY_DIFFICULTY]
              for slot in SLOTS}
    pairs = min(DAILY_PAIRS, *(len(keys) for keys in by_author.values()), *(len(i) for i in medium.values()))
    if pairs <= 0:
        return picks, used
    picks, removed, chosen = list(picks), [], []
    for slot in SLOTS:
        keys = by_author[slot]
        rng.shuffle(keys)
        keys.sort(key=lambda key: key in used)  # Unused first.
        for index, key in zip(sorted(rng.sample(medium[slot], pairs)), keys[:pairs]):
            removed.append(picks[index])
            picks[index] = key
            chosen.append(key)
    return picks, [key for key in used if key not in removed and key not in chosen] + chosen


def _option_id(value, count):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < count:
        raise ActionInvalid("Pick one of the options.")
    return value


def _order(value, count):
    if (not isinstance(value, list) or len(value) != count
            or any(isinstance(item, bool) or not isinstance(item, int) for item in value)
            or sorted(value) != list(range(count))):
        raise ActionInvalid("Put all four in order.")
    return list(value)


class WhoKnowsGame:
    key = "who_knows"
    variants = {"who_knows"}
    shows_names = True
    uses_clock = False
    default_style = ps.TEAM
    titles = wk.TITLES
    # The scoreboard's rules (play.services records each finished round).
    badge_names = wk.BADGE_NAMES
    solved_count = staticmethod(wk.solved_count)
    badges_earned = staticmethod(wk.badges_earned)
    # "How to play", for each style. A draft, for the owner's wording at CP4.
    rules = {
        ps.TEAM: [
            "Three rounds: About me, Rank It, then Predict My Answer.",
            "About me: one of you answers about themselves and the other guesses. You take turns.",
            "Rank It and Predict: answer for yourself, then predict the other's answer.",
            "Round 3: you each have 10 hearts. Put up to 3 on a guess to say how sure you are.",
            "Every right guess adds to your shared score. Beat your best round!",
        ],
        ps.RACE: [
            "Three rounds: About me, Rank It, then Predict My Answer.",
            "About me: one of you answers about themselves and the other guesses. You take turns.",
            "Rank It and Predict: answer for yourself, then predict the other's answer.",
            "Round 3: you each have 10 hearts. Put up to 3 on a guess to say how sure you are.",
            "A right guess scores for whoever guessed. Most points wins.",
        ],
    }

    @staticmethod
    def card(cards, key):
        return as_source(cards).get(key)

    # The start screen.
    def start(self, cards, seed):
        return self._choosing(seed, self.default_style, used=[], previous=None)

    def _choosing(self, seed, style, used, previous):
        return {
            "seed": seed, "phase": CHOOSING, "style": style, "style_by": None, "previous_style": previous,
            "style_notice": None, "round": 1, "round_type": ROUND_KEYS[0], "questions": [], "subjects": None,
            "shuffles": {}, "index": 0, "current": None, "submissions": {}, "used": used,
            "scores": _zeros(), "team": 0, "totals": _zeros(), "team_total": 0, "round_scores": [], "results": [],
            "ahead": {},  # {slot: {question key: a submission sent before its turn}}.
            "hearts_left": None,  # The bet round's: each player's hearts not yet spent.
        }

    def apply(self, state, action, actor_slot, cards, payload=None, seed=None, now=None, present=None):
        payload = payload or {}
        slot = str(actor_slot)
        seed = seed if seed is not None else new_seed()
        if action == "reset":
            return self._choosing(seed, state["style"], state["used"], previous=state["style"])
        phase = state["phase"]
        if phase == CHOOSING:
            if action == "style":
                return ps.pick_style(state, slot, payload.get("style"))
            if action == "start":
                return self._round(state, cards, 1, seed, new_game=True)
        elif phase == ANSWERING and action == "submit":
            return self._submit(state, slot, payload, as_source(cards))
        elif phase == JUDGING and action == "judge":
            return self._judge(state, slot, payload)
        elif phase == REVEAL and action == "next":
            return self._on_question(dict(state, style_notice=None), as_source(cards), state["index"] + 1)
        elif phase == ROUND_OVER:
            if action == "looked":  # This player's page has shown the round's end.
                return state if slot in state.get("looked", []) else dict(state, looked=sorted([*state.get("looked", []), slot]))
            if action == "next_round":
                if state["round"] >= ps.ROUNDS_PER_GAME:
                    raise ActionInvalid("That was the last round: start a new game.")
                return self._round(state, cards, state["round"] + 1, seed, new_game=False)
            if action == "new_game":
                if state["round"] < ps.ROUNDS_PER_GAME:
                    raise ActionInvalid("Finish this game first.")
                return self._round(state, cards, 1, seed, new_game=True)
        if action in ("style", "start", "submit", "judge", "next", "next_round", "new_game", "looked"):
            raise ActionInvalid("Not now.")
        raise ActionInvalid("Unknown action.")

    # Rounds and questions.
    def _round(self, state, cards, number, seed, new_game):
        source = as_source(cards)
        rng = random.Random(seed)
        round_type = ROUND_KEYS[number - 1]
        picks, used = pick_round(source, round_type, list(state["used"]), rng)
        subjects = wk.spotlight_subjects(rng.choice(SLOTS), len(picks)) if round_type == ABOUT else None
        if round_type == ABOUT:
            picks, used = place_daily(source, picks, subjects, used, rng)
        shuffles = {}
        if round_type == RANK:
            for key in picks:
                ids = list(range(wk.RANK_ITEMS))
                rng.shuffle(ids)
                shuffles[key] = ids
        new = dict(
            state, round=number, round_type=round_type, questions=picks, subjects=subjects, shuffles=shuffles,
            used=used, scores=_zeros(), team=0, results=[], submissions={}, ahead={}, looked=[],
            style_notice=state["style_notice"] if state["phase"] == CHOOSING else None,
            hearts_left={slot: bet.HEARTS for slot in SLOTS} if bet.is_bet_round(number) else None,
        )
        if new_game:
            new.update(totals=_zeros(), team_total=0, round_scores=[])
        return self._on_question(new, source, 0)

    def _on_question(self, state, source, index):
        new = dict(state, index=index, submissions={})
        if index >= len(state["questions"]):
            possible = _zeros()
            for result in state["results"]:
                for slot in (wk.other(result["subject"]),) if result["round"] == ABOUT else SLOTS:
                    possible[slot] += wk.points(result["difficulty"])
            if state.get("hearts_left") is not None:  # The bet round: its hearts on top.
                possible = {slot: value + bet.HEARTS for slot, value in possible.items()}
            summary = {"type": state["round_type"], "scores": state["scores"], "team": state["team"],
                       "possible": possible}
            return dict(new, phase=ROUND_OVER, current=None, round_scores=[*state["round_scores"], summary])
        current = self._question(state, source, index)
        if current is None:
            return self._on_question(state, source, index + 1)
        # What anyone sent ahead for this question goes in now.
        ahead = {slot: dict(sent) for slot, sent in state.get("ahead", {}).items()}
        submissions = {slot: sent.pop(current["key"]) for slot, sent in ahead.items() if current["key"] in sent}
        new.update(phase=ANSWERING, current=current, ahead=ahead, submissions=submissions)
        return self._reveal(new) if set(submissions) == set(SLOTS) else new

    @staticmethod
    def _question(state, source, index):
        """The round's question at this place, or None if it was taken out of
        the bank, or is a Daily answer no longer to be used, since the round
        was picked."""
        key = state["questions"][index]
        card = source.get(key)
        subject = state["subjects"][index] if state["subjects"] else None
        if card is None or (card["round"] == DAILY and card.get("author") != subject):
            return None
        if card["round"] == DAILY:
            return {"key": key, "round": ABOUT, "daily": True, "difficulty": wk.DAILY_DIFFICULTY,
                    "category": card["category"], "text": card["text"], "date": card.get("date"),
                    "options": [], "points": wk.points(wk.DAILY_DIFFICULTY), "subject": subject,
                    "answer": card["answer"]}
        return {"key": key, "round": card["round"], "difficulty": card["difficulty"],
                "category": card["category"], "text": card["text"], "options": list(card["options"]),
                "points": wk.points(card["difficulty"]), "subject": subject}

    # Carrying on while the other catches up.
    @staticmethod
    def _next_ahead(state, slot):
        """The place of the next question this player may answer ahead, or
        None: they still have this one to do, or nothing is left. Only the
        round's own questions: a Daily answer waits for its turn."""
        current = state["current"]
        if state["phase"] != ANSWERING or current is None:
            return None
        nothing_to_do = current.get("daily") and slot == current["subject"]
        if slot not in state["submissions"] and not nothing_to_do:
            return None
        sent = state.get("ahead", {}).get(slot, {})
        return next((i for i in range(state["index"] + 1, len(state["questions"]))
                     if state["questions"][i] not in sent and state["questions"][i].startswith("w:")), None)

    def _submit_ahead(self, state, slot, payload, source):
        index = self._next_ahead(state, slot)
        if index is None or payload.get("card") != state["questions"][index]:
            raise ActionInvalid("That question is over.")
        ahead = dict(state.get("ahead", {}))
        question = self._question(state, source, index)
        if question is None:  # Gone since the round was picked: it's skipped when its turn comes.
            return dict(state, ahead={**ahead, slot: {**ahead.get(slot, {}), state["questions"][index]: {}}})
        submission = self._checked(state, slot, question, payload)
        return dict(state, ahead={**ahead, slot: {**ahead.get(slot, {}), question["key"]: submission}})

    @staticmethod
    def _hearts_free(state, slot):
        """This player's hearts, less those on questions not yet scored."""
        waiting = [state["submissions"].get(slot) or {}, *state.get("ahead", {}).get(slot, {}).values()]
        return state["hearts_left"][slot] - sum(sent.get("hearts", 0) for sent in waiting)

    def _checked(self, state, slot, current, payload):
        """What this player sent for this question, or ActionInvalid."""
        needs = self._needs(current, slot)
        given = {name for name in ("answer", "guess", "prediction", "order", "text") if name in payload}
        if given != set(needs):
            raise ActionInvalid("Answer this one first.")
        betting = state.get("hearts_left") is not None
        if "hearts" in payload and not betting:
            raise ActionInvalid("Hearts are for round 3.")
        hearts = bet.validate_bet(payload.get("hearts", 0), self._hearts_free(state, slot)) if betting else None
        if current.get("daily"):
            return {"text": payload["text"]}
        count = len(current["options"])
        check = (lambda value: _order(value, count)) if current["round"] == RANK else (
            lambda value: _option_id(value, count))
        submission = {name: check(payload[name]) for name in needs}
        if betting:
            submission["hearts"] = hearts
        return submission

    # Submitting.
    def _needs(self, current, slot):
        if current.get("daily"):
            if slot == current["subject"]:
                raise ActionInvalid("This one's about you: the other guesses it.")
            return ("text",)
        if current["round"] == ABOUT:
            return ("answer",) if slot == current["subject"] else ("guess",)
        return NEEDS[current["round"]]

    def _submit(self, state, slot, payload, source):
        current = state["current"]
        if payload.get("card") != current["key"]:
            return self._submit_ahead(state, slot, payload, source)
        if slot in state["submissions"]:
            raise ActionInvalid("You've already answered this one.")
        submission = self._checked(state, slot, current, payload)
        if current.get("daily"):
            return self._daily_guess(state, slot, submission["text"], source)
        submissions = dict(state["submissions"], **{slot: submission})
        new = dict(state, submissions=submissions)
        return self._reveal(new) if set(submissions) == set(SLOTS) else new

    def _daily_guess(self, state, slot, text, source):
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > GUESS_MOST:
            raise ActionInvalid(f"Type a guess (at most {GUESS_MOST} characters).")
        text, current = text.strip(), state["current"]
        if "answer" not in current:  # Forgotten (a switch) since it was shown: read it again.
            card = source.get(current["key"])
            if card is None or card.get("author") != current["subject"]:
                return self._on_question(state, source, state["index"] + 1)
            current = dict(current, answer=card["answer"])
            state = dict(state, current=current)
        if wk.daily_matches(text, current["answer"]):
            return self._daily_result(state, text, got_it=True, matched=True)
        return dict(state, phase=JUDGING, submissions={slot: {"text": text}})

    def _judge(self, state, slot, payload):
        if slot != state["current"]["subject"]:
            raise ActionInvalid("Only the person it's about can say.")
        got_it = payload.get("got_it")
        if not isinstance(got_it, bool):
            raise ActionInvalid("Got it, or not quite?")
        text = state["submissions"][wk.other(slot)]["text"]
        return self._daily_result(state, text, got_it=got_it, matched=False)

    def _daily_result(self, state, text, got_it, matched):
        current = state["current"]
        result = {**wk.score_daily(current["subject"], got_it), "key": current["key"], "text": current["text"],
                  "options": [], "shown": None, "matched": matched, "date": current.get("date"),
                  "picks": {"answer_text": current["answer"], "guess_text": text}}
        return self._scored(state, result)

    def _reveal(self, state):
        current, sent = state["current"], state["submissions"]
        round_ = current["round"]
        if round_ == ABOUT:
            subject = current["subject"]
            answer, guess = sent[subject]["answer"], sent[wk.other(subject)]["guess"]
            result = wk.score_about(current["difficulty"], subject=subject, answer=answer, guess=guess)
            picks = {"answer": answer, "guess": guess}
        elif round_ == PREDICT:
            answers = {slot: sent[slot]["answer"] for slot in SLOTS}
            predictions = {slot: sent[slot]["prediction"] for slot in SLOTS}
            result = wk.score_predict(current["difficulty"], answers=answers, predictions=predictions)
            picks = {"answers": answers, "predictions": predictions}
        else:
            orders = {slot: sent[slot]["order"] for slot in SLOTS}
            predictions = {slot: sent[slot]["prediction"] for slot in SLOTS}
            result = wk.score_rank(current["difficulty"], orders=orders, predictions=predictions)
            picks = {"orders": orders, "predictions": predictions}
        result = {**result, "key": current["key"], "text": current["text"], "options": current["options"],
                  "shown": state["shuffles"].get(current["key"]), "picks": picks}
        if state.get("hearts_left") is not None:
            hearts = {slot: sent[slot].get("hearts", 0) for slot in SLOTS}
            result.update(hearts=hearts, change={
                slot: bet.settle(result["right"][slot], current["points"], hearts[slot], final=False)
                for slot in SLOTS})  # No double final in this game.
        return self._scored(state, result)

    @staticmethod
    def _scored(state, result):
        new = dict(state, phase=REVEAL, submissions={}, results=[*state["results"], result])
        if "change" in result:  # The bet round: hearts in, and the round's score never below 0.
            change, left = result["change"], state["hearts_left"]
            scores = {slot: bet.floor_round(state["scores"][slot] + change[slot]) for slot in SLOTS}
            team = bet.floor_round(state["team"] + wk.team_score(change))
            new["hearts_left"] = {slot: left[slot] - result["hearts"][slot] for slot in SLOTS}
        else:
            scores = {slot: state["scores"][slot] + result["points"][slot] for slot in SLOTS}
            team = state["team"] + wk.team_score(result["points"])
        totals = {slot: state["totals"][slot] + scores[slot] - state["scores"][slot] for slot in SLOTS}
        return dict(new, scores=scores, totals=totals, team=team,
                    team_total=state["team_total"] + team - state["team"])

    # What a player sees.
    def _current_view(self, state, mine):
        return self._question_view(state, state["current"], mine)

    @staticmethod
    def _question_view(state, current, mine):
        if current is None:
            return None
        ids = state["shuffles"].get(current["key"]) or list(range(len(current["options"])))
        subject = current["subject"]
        view = {
            "key": current["key"], "text": current["text"], "category": current["category"],
            "difficulty": current["difficulty"], "points": current["points"],
            "options": [{"id": i, "text": current["options"][i]} for i in ids],
            "subject": ps.relative(subject, int(mine)) if subject else None,
            "role": "both" if subject is None else ("subject" if subject == mine else "guesser"),
        }
        if current.get("daily"):  # Never the answer: that's shown once it's guessed.
            view.update(daily=True, date=current.get("date"))
        return view

    @staticmethod
    def _outcome(result, mine):
        theirs = wk.other(mine)
        picks = result.get("picks") or {}
        outcome = {"key": result["key"], "text": result["text"], "round": result["round"],
                   "difficulty": result["difficulty"],
                   "options": [{"id": i, "text": result["options"][i]}
                               for i in (result.get("shown") or range(len(result["options"])))],
                   "my_points": result["points"][mine], "partner_points": result["points"][theirs],
                   "team_points": wk.team_score(result["points"])}
        if result["round"] == ABOUT:
            outcome.update(subject=ps.relative(result["subject"], int(mine)), answer=picks.get("answer"),
                           guess=picks.get("guess"), right=result["right"][wk.other(result["subject"])])
            if result.get("daily"):
                outcome.update(daily=True, date=result.get("date"), matched=result.get("matched"),
                               answer_text=picks.get("answer_text"), guess_text=picks.get("guess_text"))
        else:
            own, predicted = ("orders", "predictions") if result["round"] == RANK else ("answers", "predictions")
            mine_key = "my_order" if result["round"] == RANK else "my_answer"
            theirs_key = "partner_order" if result["round"] == RANK else "partner_answer"
            outcome.update({
                mine_key: picks.get(own, {}).get(mine), theirs_key: picks.get(own, {}).get(theirs),
                "my_prediction": picks.get(predicted, {}).get(mine),
                "partner_prediction": picks.get(predicted, {}).get(theirs),
                "my_right": result["right"][mine], "partner_right": result["right"][theirs],
            })
            if result["round"] == RANK:
                outcome.update(my_exact=result["exact"][mine], partner_exact=result["exact"][theirs])
        if "hearts" in result:  # The bet round's: shown at the reveal, never before.
            outcome.update(my_hearts=result["hearts"][mine], partner_hearts=result["hearts"][theirs],
                           my_change=result["change"][mine], partner_change=result["change"][theirs])
        return outcome

    def view(self, state, viewer_slot, cards=None):
        """What one player may see: never the other's submission before the
        question's reveal."""
        mine, theirs = str(viewer_slot), str(3 - int(viewer_slot))
        team = state["style"] == ps.TEAM
        phase = state["phase"]
        left = state.get("hearts_left")
        if left is not None:  # Your own hearts, counting the bet you've sent on this question.
            left = self._hearts_free(state, mine) if phase == ANSWERING else left[mine]
        view = {
            **ps.style_view(state, viewer_slot, self.default_style),
            "phase": phase, "round": state["round"], "rounds": ps.ROUNDS_PER_GAME,
            "round_type": state["round_type"], "round_name": ROUND_NAMES[state["round_type"]],
            "number": min(state["index"] + 1, len(state["questions"])), "total": len(state["questions"]),
            "rules": self.rules[state["style"]],
            "bet_round": state.get("hearts_left") is not None, "hearts_left": left,
            "hearts_most": bet.MOST, "hearts_labels": {str(n): label for n, label in bet.LABELS.items()},
            "current": self._current_view(state, mine) if phase in (ANSWERING, JUDGING, REVEAL) else None,
            "mine": None, "partner_done": False, "outcome": None, "judging": None, "previous": None, "results": None, "ahead": None,
            "game_over": phase == ROUND_OVER and state["round"] >= ps.ROUNDS_PER_GAME,
            "stars": None, "news": None, "round_winner": None, "game_winner": None, "new_best": None,
            "rounds_played": [{"team": r["team"]} if team else {"mine": r["scores"][mine], "partner": r["scores"][theirs]}
                              for r in state["round_scores"]],
        }
        if team:
            view.update(team_score=state["team"], team_total=state["team_total"])
        else:
            view.update(my_score=state["scores"][mine], partner_score=state["scores"][theirs],
                        totals={"mine": state["totals"][mine], "partner": state["totals"][theirs]})
        if phase == ANSWERING:
            own = state["submissions"].get(mine)
            view.update(mine=dict(own) if own else None, partner_done=theirs in state["submissions"])
            if state["results"]:
                view["previous"] = self._outcome(state["results"][-1], mine)
            index = self._next_ahead(state, mine)
            question = self._question(state, as_source(cards), index) if index is not None and cards is not None else None
            if question:  # Yours to carry on with while the other catches up.
                view["ahead"] = {"number": index + 1, "current": self._question_view(state, question, mine)}
        elif phase == JUDGING:  # Everything it needs is in: both see the answer and the guess.
            current = state["current"]
            view["judging"] = {"answer_text": current["answer"],
                               "guess_text": state["submissions"][wk.other(current["subject"])]["text"],
                               "can_judge": mine == current["subject"]}
            if state["results"]:
                view["previous"] = self._outcome(state["results"][-1], mine)
        elif phase == REVEAL:
            view["outcome"] = self._outcome(state["results"][-1], mine)
        elif phase == ROUND_OVER:
            view["partner_looked"] = theirs in state.get("looked", [])
            view["i_looked"] = mine in state.get("looked", [])
            view["results"] = [self._outcome(result, mine) for result in state["results"]]
            rounds = state["round_scores"]
            last = rounds[-1]
            score = (lambda r: r["team"]) if team else (lambda r: r["scores"][mine])  # noqa: E731
            possible = (lambda r: sum(r["possible"].values())) if team else (lambda r: r["possible"][mine])  # noqa: E731
            view["stars"] = {"round": ps.stars(score(last), possible(last)),
                             "game": ps.stars(sum(map(score, rounds)), sum(map(possible, rounds)))
                             if view["game_over"] else None}
            if last.get("new_badges") or last.get("new_title"):
                view["news"] = {"badges": [wk.BADGE_NAMES[key] for key in last.get("new_badges", [])],
                                "title": last.get("new_title")}
            if team:
                view["new_best"] = bool(last.get("new_best"))
            else:
                view["round_winner"] = ps.relative(wk.race_winner(state["scores"]), int(mine)) or "tie"
                if view["game_over"]:
                    view["game_winner"] = ps.relative(wk.race_winner(state["totals"]), int(mine)) or "tie"
        return view

    # The service's hooks.
    @staticmethod
    def forget_answers(state):
        """Answers and guesses go (switching games, the space closing);
        the questions asked and the points stay."""
        results = [{key: value for key, value in result.items() if key != "picks"} for result in state["results"]]
        new = dict(state, submissions={}, ahead={}, results=results)
        current = state.get("current")
        if current and current.get("daily"):  # Its copy of the answer goes; read again on return.
            new["current"] = {key: value for key, value in current.items() if key != "answer"}
            if state["phase"] == JUDGING:
                new["phase"] = ANSWERING
        return new

    def insert_card(self, state, card, seed):
        return state  # Custom questions never join this game.

    def refit(self, state, cards, seed, added=()):
        """The bank is Sweet only (owner, 2026-12-11): a comfort change
        never takes a question away. One taken out of the bank is skipped
        when its turn comes."""
        return state
