"""Who Knows Who Best, CP6: questions from saved Daily answers, in the
game on its own (docs/WHO_KNOWS_PLAN.md §2 "Daily-answer questions" and
§6). Pure functions: no database. Which answers may be used at all is
play.who_knows_daily's (test_who_knows_daily.py).

They're spotlight questions in Round 1, in pairs (one about each of you),
at most two pairs a game, and none unless both of you have one. Each
takes the place of a medium question about the same person. Only the
other guesses, by typing; a guess that matches after normalising counts
at once, otherwise the person it's about taps Got it or Not quite, once,
and the question stays open until they do."""

import json

from django.test import SimpleTestCase

from play.games import ActionInvalid
from play.games import play_style as style
from play.games.who_knows import WhoKnowsGame

from .test_who_knows_game import CARDS, answer_all, started

GAME = WhoKnowsGame()
ANSWER = "A quiet beach in Ghana"


def daily(author, number, answer=ANSWER):
    return {"key": f"wd:{author}{number}", "round": "daily", "author": author, "difficulty": "medium",
            "category": "Daily Question", "text": f"Dream holiday {author}{number}?", "date": "3 Nov",
            "answer": answer, "options": []}


def with_daily(per_author=1, authors=("1", "2"), answer=ANSWER):
    return [*CARDS, *(daily(author, n, answer) for author in authors for n in range(per_author))]


def daily_indexes(state):
    return [i for i, key in enumerate(state["questions"]) if key.startswith("wd:")]


def to_first_daily(state, cards):
    """Answer everything before Round 1's first Daily-answer question."""
    while not state["current"].get("daily"):
        state = GAME.apply(answer_all(state, cards=cards), "next", 1, cards)
    return state


def guesser(state):
    return "2" if state["current"]["subject"] == "1" else "1"


def guess(state, cards, text, slot=None):
    return GAME.apply(state, "submit", int(slot or guesser(state)), cards,
                      {"card": state["current"]["key"], "text": text})


class PickingTests(SimpleTestCase):
    def test_none_without_daily_answers(self):
        self.assertEqual(daily_indexes(started()), [])

    def test_none_unless_both_have_one(self):
        cards = with_daily(per_author=3, authors=("1",))
        self.assertEqual(daily_indexes(started(cards=cards)), [])

    def test_a_pair_each_in_place_of_a_medium_question_about_the_same_person(self):
        cards = with_daily(per_author=1)
        state = started(cards=cards)
        indexes = daily_indexes(state)
        self.assertEqual(len(indexes), 2)
        by_key = {card["key"]: card for card in cards}
        for index in indexes:
            key = state["questions"][index]
            self.assertEqual(state["subjects"][index], by_key[key]["author"])  # About the person who wrote it.
        # Still 10 questions; each person still 1 easy, 3 medium (a Daily one is medium) and 1 hard.
        self.assertEqual(len(state["questions"]), 10)
        for subject in ("1", "2"):
            mix = sorted(by_key[key]["difficulty"] for key, who in zip(state["questions"], state["subjects"])
                         if who == subject)
            self.assertEqual(mix, ["easy", "hard", "medium", "medium", "medium"])

    def test_at_most_two_pairs(self):
        state = started(cards=with_daily(per_author=3))
        self.assertEqual(len(daily_indexes(state)), 4)
        subjects = [state["subjects"][i] for i in daily_indexes(state)]
        self.assertEqual(sorted(subjects), ["1", "1", "2", "2"])

    def test_only_in_round_one(self):
        cards = with_daily(per_author=3)
        state = started(cards=cards)
        while state["phase"] != "round_over":
            state = GAME.apply(self.settle(state, cards), "next", 1, cards)
        for _ in range(2):
            state = GAME.apply(state, "next_round", 1, cards, seed=5)
            self.assertEqual(daily_indexes(state), [])
            while state["phase"] != "round_over":
                state = GAME.apply(answer_all(state, cards=cards), "next", 1, cards)

    def test_one_gone_before_its_turn_is_skipped(self):
        cards = with_daily(per_author=1)
        state = started(cards=cards)
        gone = state["questions"][daily_indexes(state)[0]]
        fewer = [card for card in cards if card["key"] != gone]
        played = []
        while state["phase"] != "round_over":
            played.append(state["current"]["key"])
            state = GAME.apply(self.settle(state, fewer), "next", 1, fewer)
        self.assertNotIn(gone, played)
        self.assertEqual(len(played), 9)

    @staticmethod
    def settle(state, cards):
        if state["current"].get("daily"):
            return guess(state, cards, ANSWER)  # Matches: settled at once.
        return answer_all(state, cards=cards)


class GuessingTests(SimpleTestCase):
    def setUp(self):
        self.cards = with_daily(per_author=1)
        self.state = to_first_daily(started(cards=self.cards), self.cards)

    def test_what_each_sees_before_the_reveal_never_has_the_answer(self):
        state = self.state
        for slot in ("1", "2"):
            view = GAME.view(state, int(slot))
            current = view["current"]
            self.assertTrue(current["daily"])
            self.assertEqual((current["date"], current["options"]), ("3 Nov", []))
            self.assertEqual(current["role"], "subject" if slot == state["current"]["subject"] else "guesser")
            self.assertNotIn(ANSWER, json.dumps(view))

    def test_only_the_other_guesses_and_the_guess_must_be_typed(self):
        state = self.state
        with self.assertRaises(ActionInvalid):
            guess(state, self.cards, ANSWER, slot=state["current"]["subject"])
        for bad in ("", "   ", "x" * 101):
            with self.assertRaises(ActionInvalid):
                guess(state, self.cards, bad)
        with self.assertRaises(ActionInvalid):
            GAME.apply(state, "submit", int(guesser(state)), self.cards, {"card": state["current"]["key"], "guess": 0})

    def test_a_matching_guess_counts_at_once_for_two_points(self):
        state = guess(self.state, self.cards, "a quiet BEACH in ghana!")
        self.assertEqual(state["phase"], "reveal")
        result = state["results"][-1]
        self.assertEqual((result["right"], result["daily"], result["matched"]), ({guesser(self.state): True}, True, True))
        self.assertEqual(state["team"] - self.state["team"], 2)
        outcome = GAME.view(state, int(guesser(self.state)))["outcome"]
        self.assertEqual((outcome["answer_text"], outcome["guess_text"], outcome["right"]),
                         (ANSWER, "a quiet BEACH in ghana!", True))

    def test_otherwise_both_see_it_and_only_the_person_its_about_says(self):
        subject, other = self.state["current"]["subject"], guesser(self.state)
        state = guess(self.state, self.cards, "Somewhere warm")
        self.assertEqual(state["phase"], "judging")
        for slot in (subject, other):
            judging = GAME.view(state, int(slot))["judging"]
            self.assertEqual((judging["answer_text"], judging["guess_text"]), (ANSWER, "Somewhere warm"))
            self.assertEqual(judging["can_judge"], slot == subject)
        with self.assertRaises(ActionInvalid):
            GAME.apply(state, "judge", int(other), self.cards, {"got_it": True})
        with self.assertRaises(ActionInvalid):
            GAME.apply(state, "next", int(subject), self.cards)  # Stays open until it's settled.
        with self.assertRaises(ActionInvalid):
            GAME.apply(state, "judge", int(subject), self.cards, {"got_it": "yes"})
        got = GAME.apply(state, "judge", int(subject), self.cards, {"got_it": True})
        self.assertEqual(got["phase"], "reveal")
        self.assertEqual(got["team"] - self.state["team"], 2)
        self.assertFalse(got["results"][-1]["matched"])
        with self.assertRaises(ActionInvalid):
            GAME.apply(got, "judge", int(subject), self.cards, {"got_it": False})  # Once.
        missed = GAME.apply(state, "judge", int(subject), self.cards, {"got_it": False})
        self.assertEqual(missed["team"], self.state["team"])
        self.assertFalse(GAME.view(missed, int(other))["outcome"]["right"])

    def test_switching_away_forgets_the_copy_and_coming_back_reads_it_again(self):
        state = guess(self.state, self.cards, "Somewhere warm")  # Waiting for the tap.
        forgotten = GAME.forget_answers(state)
        self.assertNotIn(ANSWER, json.dumps(forgotten))
        self.assertEqual(forgotten["phase"], "answering")  # The guess went too: guess again.
        again = guess(forgotten, self.cards, ANSWER)
        self.assertEqual((again["phase"], again["results"][-1]["right"]), ("reveal", {guesser(self.state): True}))
        # Deleted (or the switch turned off) meanwhile: on to the next question.
        gone = [card for card in self.cards if card["key"] != self.state["current"]["key"]]
        skipped = guess(forgotten, gone, ANSWER)
        self.assertEqual(skipped["index"], self.state["index"] + 1)
        self.assertNotEqual(skipped["current"]["key"], self.state["current"]["key"])

    def test_in_race_the_guesser_scores(self):
        cards = self.cards
        state = to_first_daily(started(style.RACE, cards=cards), cards)
        other = guesser(state)
        after = guess(state, cards, ANSWER)
        self.assertEqual(after["scores"][other] - state["scores"][other], 2)
        self.assertEqual(after["scores"][state["current"]["subject"]], state["scores"][state["current"]["subject"]])

    def test_the_answer_goes_when_answers_are_forgotten_and_when_the_round_moves_on(self):
        state = guess(self.state, self.cards, "Somewhere warm")
        forgotten = GAME.forget_answers(state)
        self.assertNotIn(ANSWER, json.dumps(forgotten))
        self.assertNotIn("Somewhere warm", json.dumps(forgotten))
        state = GAME.apply(state, "judge", int(self.state["current"]["subject"]), self.cards, {"got_it": True})
        while state["phase"] != "round_over":
            state = GAME.apply(state, "next", 1, self.cards)
            if state["phase"] == "answering":
                state = PickingTests.settle(state, self.cards)
        state = GAME.apply(state, "next_round", 1, self.cards, seed=5)
        self.assertNotIn(ANSWER, json.dumps(state))
