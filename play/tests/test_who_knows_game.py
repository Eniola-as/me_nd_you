"""Who Knows Who Best, CP3: the game's state machine on its own
(docs/WHO_KNOWS_PLAN.md §2, §3 and §7). The start screen and its style
step, About me's spotlight, Rank It and Predict both at once (round 2 and
round 3, the bet round, since 2026-12-13: test_who_knows_bet), the reveal,
round summaries, final results and Play again, with no repeats. Nothing
anyone submits is seen by the other before the reveal, and a question is
scored once. Pure functions: no database."""

import json

from django.test import SimpleTestCase

from game.who_knows import ABOUT, PREDICT, RANK
from play.games import ActionInvalid, get_game
from play.games import play_style as style
from play.games import who_knows_scoring as wk
from play.games.who_knows import WhoKnowsGame

GAME = WhoKnowsGame()
LETTER = {ABOUT: "A", PREDICT: "P", RANK: "R"}


def make_cards(per=8, rounds=(ABOUT, PREDICT, RANK)):
    """`per` questions of each difficulty in each round."""
    cards = []
    for round_ in rounds:
        for difficulty in ("easy", "medium", "hard"):
            for number in range(per):
                ref = f"WK-{LETTER[round_]}-{difficulty[0]}{number:02d}"
                options = ["One", "Two", "Three", "Four"] if round_ == RANK else ["One", "Two", "Three"]
                cards.append({"key": f"w:{ref}", "round": round_, "difficulty": difficulty, "category": "Food",
                              "text": f"Question {ref}?", "options": options})
    return cards


CARDS = make_cards()


def started(style_=None, seed=7, cards=CARDS):
    state = GAME.start(cards, seed=seed)
    if style_:
        state = GAME.apply(state, "style", 1, cards, {"style": style_})
    return GAME.apply(state, "start", 1, cards, seed=seed)


def guesser_of(state):
    return "2" if state["current"]["subject"] == "1" else "1"


def submit(state, slot, cards=CARDS, **payload):
    return GAME.apply(state, "submit", int(slot), cards, {"card": state["current"]["key"], **payload})


def answer_all(state, right=True, cards=CARDS):
    """Both players' submissions for the question on screen: all right, or
    all wrong."""
    round_ = state["current"]["round"]
    if round_ == ABOUT:
        subject = state["current"]["subject"]
        state = submit(state, subject, cards, answer=0)
        return submit(state, guesser_of(state), cards, guess=0 if right else 1)
    if round_ == PREDICT:
        state = submit(state, "1", cards, answer=0, prediction=1 if right else 2)
        return submit(state, "2", cards, answer=1, prediction=0 if right else 2)
    state = submit(state, "1", cards, order=[0, 1, 2, 3], prediction=[3, 2, 1, 0] if right else [0, 1, 2, 3])
    return submit(state, "2", cards, order=[3, 2, 1, 0], prediction=[0, 1, 2, 3] if right else [3, 2, 1, 0])


def play_round(state, right=True, cards=CARDS):
    while state["phase"] != "round_over":
        state = answer_all(state, right, cards)
        state = GAME.apply(state, "next", 1, cards)
    return state


def play_game(state, cards=CARDS):
    state = play_round(state, cards=cards)
    for _ in range(2):
        state = play_round(GAME.apply(state, "next_round", 1, cards, seed=3), cards=cards)
    return state


class StartScreenTests(SimpleTestCase):
    def test_it_opens_on_the_style_step_with_team_up_as_the_default(self):
        state = GAME.start(CARDS, seed=1)
        view = GAME.view(state, 1)
        self.assertEqual(view["phase"], "choosing")
        self.assertEqual((view["style"], view["default_style"]), (style.TEAM, style.TEAM))
        self.assertEqual(view["styles"], list(style.STYLES))
        self.assertIsNone(view["style_by"])
        self.assertIsNone(view["current"])  # No question before Start.

    def test_either_player_picks_and_the_last_pick_before_start_wins(self):
        state = GAME.start(CARDS, seed=1)
        state = GAME.apply(state, "style", 2, CARDS, {"style": style.RACE})
        self.assertEqual((GAME.view(state, 1)["style_by"], GAME.view(state, 2)["style_by"]), ("partner", "you"))
        state = GAME.apply(state, "style", 1, CARDS, {"style": style.TEAM})
        state = GAME.apply(state, "start", 2, CARDS, seed=1)
        self.assertEqual(state["style"], style.TEAM)

    def test_an_unknown_style_is_refused(self):
        with self.assertRaises(ActionInvalid):
            GAME.apply(GAME.start(CARDS, seed=1), "style", 1, CARDS, {"style": "solo"})

    def test_after_a_reset_a_changed_style_is_shown_to_the_other_player(self):
        state = GAME.apply(started(), "reset", 1, CARDS, seed=2)
        self.assertEqual(state["phase"], "choosing")
        state = GAME.apply(state, "style", 1, CARDS, {"style": style.RACE})
        self.assertEqual(GAME.view(state, 2)["style_notice"], {"style": style.RACE})
        self.assertIsNone(GAME.view(state, 1)["style_notice"])

    def test_the_rules_for_each_style(self):
        for style_ in style.STYLES:
            self.assertTrue(GAME.rules[style_])
        self.assertEqual(GAME.view(started(), 1)["rules"], GAME.rules[style.TEAM])

    def test_nothing_else_works_on_the_start_screen(self):
        with self.assertRaises(ActionInvalid):
            GAME.apply(GAME.start(CARDS, seed=1), "submit", 1, CARDS, {"card": "w:WK-A-e00", "answer": 0})


class RoundShapeTests(SimpleTestCase):
    def test_round_one_is_about_me_two_easy_six_medium_two_hard_easiest_first(self):
        state = started()
        self.assertEqual((state["round"], state["round_type"]), (1, ABOUT))
        difficulties = [GAME.card(CARDS, key)["difficulty"] for key in state["questions"]]
        self.assertEqual(difficulties, ["easy"] * 2 + ["medium"] * 6 + ["hard"] * 2)

    def test_the_subjects_take_turns_and_each_gets_one_easy_three_medium_one_hard(self):
        state = started()
        subjects = state["subjects"]
        self.assertEqual(subjects, wk.spotlight_subjects(subjects[0]))
        for slot in style.SLOTS:
            mine = [GAME.card(CARDS, key)["difficulty"] for key, subject in zip(state["questions"], subjects)
                    if subject == slot]
            self.assertEqual({d: mine.count(d) for d in ("easy", "medium", "hard")}, wk.SUBJECT_MIX)

    def test_the_first_subject_comes_from_the_seed(self):
        firsts = {started(seed=seed)["subjects"][0] for seed in range(1, 30)}
        self.assertEqual(firsts, {"1", "2"})
        self.assertEqual(started(seed=5)["subjects"], started(seed=5)["subjects"])

    def test_rounds_two_and_three_are_rank_it_and_predict_three_four_three(self):
        state = play_round(started())
        state = GAME.apply(state, "next_round", 1, CARDS, seed=3)
        self.assertEqual((state["round"], state["round_type"]), (2, RANK))
        self.assertTrue(all(GAME.card(CARDS, key)["round"] == RANK for key in state["questions"]))
        self.assertIsNone(state["subjects"])
        state = GAME.apply(play_round(state), "next_round", 1, CARDS, seed=3)
        self.assertEqual((state["round"], state["round_type"]), (3, PREDICT))
        difficulties = [GAME.card(CARDS, key)["difficulty"] for key in state["questions"]]
        self.assertEqual(difficulties, ["easy"] * 3 + ["medium"] * 4 + ["hard"] * 3)

    def test_a_round_only_uses_its_own_round_type(self):
        state = started()
        self.assertTrue(all(GAME.card(CARDS, key)["round"] == ABOUT for key in state["questions"]))

    def test_a_short_difficulty_is_filled_from_the_nearest_one(self):
        cards = [card for card in make_cards(per=8) if not (card["round"] == ABOUT and card["difficulty"] == "hard")]
        state = started(cards=cards)
        difficulties = [GAME.card(cards, key)["difficulty"] for key in state["questions"]]
        self.assertEqual(len(difficulties), 10)
        self.assertEqual(difficulties.count("hard"), 0)
        self.assertEqual(difficulties.count("medium"), 8)

    def test_rank_it_items_are_shuffled_for_each_game_and_kept_in_the_state(self):
        orders = set()
        for seed in range(1, 12):
            state = GAME.apply(play_round(started(seed=seed)), "next_round", 1, CARDS, seed=seed)
            shown = GAME.view(state, 1)["current"]["options"]
            self.assertEqual(sorted(option["id"] for option in shown), [0, 1, 2, 3])
            self.assertEqual([o["text"] for o in shown], [state["current"]["options"][o["id"]] for o in shown])
            orders.add(tuple(option["id"] for option in shown))
        self.assertGreater(len(orders), 1)

    def test_about_me_and_predict_options_keep_the_files_order(self):
        view = GAME.view(started(), 1)
        self.assertEqual([option["id"] for option in view["current"]["options"]], [0, 1, 2])


class AboutMeTests(SimpleTestCase):
    def test_each_screen_says_whose_question_it_is(self):
        state = started()
        subject = state["current"]["subject"]
        self.assertEqual(GAME.view(state, int(subject))["current"]["subject"], "you")
        self.assertEqual(GAME.view(state, int(guesser_of(state)))["current"]["subject"], "partner")
        self.assertEqual(GAME.view(state, int(subject))["current"]["role"], "subject")
        self.assertEqual(GAME.view(state, int(guesser_of(state)))["current"]["role"], "guesser")

    def test_the_subject_answers_and_the_other_guesses(self):
        state = started()
        with self.assertRaises(ActionInvalid):
            submit(state, state["current"]["subject"], guess=0)
        with self.assertRaises(ActionInvalid):
            submit(state, guesser_of(state), answer=0)

    def test_a_right_guess_scores_for_the_guesser_only(self):
        state = started()  # The first question is easy.
        guesser = guesser_of(state)
        state = submit(state, state["current"]["subject"], answer=2)
        self.assertEqual(state["phase"], "answering")  # Waiting for the guess.
        state = submit(state, guesser, guess=2)
        self.assertEqual(state["phase"], "reveal")
        self.assertEqual(state["results"][-1]["points"][guesser], 1)
        self.assertEqual(sum(state["results"][-1]["points"].values()), 1)

    def test_the_reveal_shows_the_answer_and_the_guess(self):
        state = started()
        subject, guesser = state["current"]["subject"], guesser_of(state)
        state = submit(submit(state, guesser, guess=1), subject, answer=0)
        outcome = GAME.view(state, int(guesser))["outcome"]
        self.assertEqual((outcome["subject"], outcome["answer"], outcome["guess"]), ("partner", 0, 1))
        self.assertEqual((outcome["my_points"], outcome["partner_points"]), (0, 0))
        self.assertFalse(outcome["right"])
        self.assertEqual(GAME.view(state, int(subject))["outcome"]["subject"], "you")


class PredictTests(SimpleTestCase):
    def predict_round(self):
        state = GAME.apply(play_round(started()), "next_round", 1, CARDS, seed=3)
        return GAME.apply(play_round(state), "next_round", 1, CARDS, seed=3)

    def test_each_player_sends_their_answer_and_their_prediction_together(self):
        state = self.predict_round()
        self.assertEqual(GAME.view(state, 1)["current"]["role"], "both")
        for payload in ({"answer": 0}, {"prediction": 1}, {"guess": 1}, {"answer": 0, "prediction": 9}):
            with self.subTest(payload):
                with self.assertRaises(ActionInvalid):
                    submit(state, "1", **payload)

    def test_the_reveal_shows_all_four_answers(self):
        state = self.predict_round()
        state = submit(state, "1", answer=0, prediction=1)
        state = submit(state, "2", answer=1, prediction=2)
        outcome = GAME.view(state, 2)["outcome"]
        self.assertEqual((outcome["my_answer"], outcome["partner_answer"]), (1, 0))
        self.assertEqual((outcome["my_prediction"], outcome["partner_prediction"]), (2, 1))
        self.assertEqual((outcome["my_points"], outcome["partner_points"]), (0, 1))  # Easy: 1.


class RankItTests(SimpleTestCase):
    def rank_round(self):
        return GAME.apply(play_round(started()), "next_round", 1, CARDS, seed=3)

    def test_an_order_and_a_prediction_must_each_hold_all_four_items_once(self):
        state = self.rank_round()
        for payload in ({"order": [0, 1, 2], "prediction": [0, 1, 2, 3]},
                        {"order": [0, 1, 2, 3], "prediction": [0, 0, 2, 3]},
                        {"order": [0, 1, 2, 4], "prediction": [0, 1, 2, 3]},
                        {"order": "0123", "prediction": [0, 1, 2, 3]},
                        {"order": [0, 1, 2, 3]}):
            with self.subTest(payload):
                with self.assertRaises(ActionInvalid):
                    submit(state, "1", **payload)

    def test_scored_as_approved_and_both_orders_shown_at_the_reveal(self):
        state = self.rank_round()  # Easy first: the exact order 1, the top pick only 1 too.
        state = submit(state, "1", order=[0, 1, 2, 3], prediction=[3, 1, 2, 0])  # Top pick only.
        state = submit(state, "2", order=[3, 2, 1, 0], prediction=[1, 0, 2, 3])  # Wrong top pick.
        result = state["results"][-1]
        self.assertEqual(result["points"], {"1": 1, "2": 0})
        outcome = GAME.view(state, 1)["outcome"]
        self.assertEqual((outcome["my_order"], outcome["partner_order"]), ([0, 1, 2, 3], [3, 2, 1, 0]))
        self.assertEqual(outcome["partner_prediction"], [1, 0, 2, 3])
        self.assertFalse(outcome["my_exact"])


class HiddenUntilRevealTests(SimpleTestCase):
    """Server-side hiding (plan §7): before the reveal, nothing the other
    player submitted is in what a player is sent."""

    def assert_only_done_changes(self, before, after, viewer):
        a, b = GAME.view(before, viewer), GAME.view(after, viewer)
        self.assertFalse(a["partner_done"])
        self.assertTrue(b["partner_done"])
        self.assertEqual(dict(a, partner_done=None), dict(b, partner_done=None))

    def test_about_me(self):
        state = started()
        subject, guesser = state["current"]["subject"], guesser_of(state)
        after = submit(state, subject, answer=2)
        self.assert_only_done_changes(state, after, int(guesser))
        after_guess = submit(state, guesser, guess=1)
        self.assert_only_done_changes(state, after_guess, int(subject))

    def test_predict_and_rank_it(self):
        state = GAME.apply(play_round(started()), "next_round", 1, CARDS, seed=3)
        self.assert_only_done_changes(state, submit(state, "2", order=[2, 3, 1, 0], prediction=[1, 3, 2, 0]), 1)
        state = GAME.apply(play_round(state), "next_round", 1, CARDS, seed=3)
        self.assert_only_done_changes(state, submit(state, "1", answer=2, prediction=1, hearts=2), 2)

    def test_your_own_submission_is_shown_back_to_you(self):
        state = GAME.apply(play_round(started()), "next_round", 1, CARDS, seed=3)
        state = GAME.apply(play_round(state), "next_round", 1, CARDS, seed=3)
        state = submit(state, "1", answer=2, prediction=1)
        self.assertEqual(GAME.view(state, 1)["mine"], {"answer": 2, "prediction": 1, "hearts": 0})
        self.assertIsNone(GAME.view(state, 2)["mine"])
        self.assertNotIn("submissions", json.dumps(GAME.view(state, 2)))

    def test_the_round_summary_and_reveal_only_hold_finished_questions(self):
        state = started()
        state = submit(state, state["current"]["subject"], answer=2)
        view = GAME.view(state, int(guesser_of(state)))
        self.assertIsNone(view["outcome"])
        self.assertIsNone(view["results"])


class ScoredOnceTests(SimpleTestCase):
    def test_the_same_submission_twice_is_refused(self):
        state = GAME.apply(play_round(started()), "next_round", 1, CARDS, seed=3)
        state = GAME.apply(play_round(state), "next_round", 1, CARDS, seed=3)
        once = submit(state, "1", answer=0, prediction=1)
        with self.assertRaises(ActionInvalid):
            submit(once, "1", answer=0, prediction=1)
        with self.assertRaises(ActionInvalid):
            submit(once, "1", answer=2, prediction=2)  # No changing it either.

    def test_a_submission_after_the_reveal_is_refused_and_scores_nothing(self):
        state = answer_all(started())
        with self.assertRaises(ActionInvalid):
            submit(state, guesser_of(state), guess=0)
        self.assertEqual(len(state["results"]), 1)

    def test_a_submission_for_another_question_is_refused(self):
        state = started()
        with self.assertRaises(ActionInvalid):
            GAME.apply(state, "submit", int(state["current"]["subject"]), CARDS, {"card": "w:WK-A-h07", "answer": 0})

    def test_an_option_that_isnt_there_is_refused(self):
        state = started()
        for bad in (3, -1, "0", None, True):
            with self.subTest(bad):
                with self.assertRaises(ActionInvalid):
                    submit(state, state["current"]["subject"], answer=bad)


class RevealAndRoundTests(SimpleTestCase):
    def test_next_from_either_player_moves_on_and_the_last_reveal_stays_visible(self):
        state = answer_all(started())
        state = GAME.apply(state, "next", 2, CARDS)
        self.assertEqual((state["phase"], state["index"]), ("answering", 1))
        previous = GAME.view(state, 1)["previous"]
        self.assertEqual(previous["key"], state["results"][0]["key"])
        self.assertIsNone(GAME.view(started(), 1)["previous"])

    def test_next_only_works_on_the_reveal(self):
        with self.assertRaises(ActionInvalid):
            GAME.apply(started(), "next", 1, CARDS)

    def test_the_round_ends_after_ten_questions_with_its_summary(self):
        state = play_round(started())
        self.assertEqual(state["phase"], "round_over")
        view = GAME.view(state, 1)
        self.assertEqual(len(view["results"]), 10)
        self.assertEqual(view["results"][0]["text"], GAME.card(CARDS, state["questions"][0])["text"])
        self.assertFalse(view["game_over"])

    def test_team_up_a_perfect_about_me_round_is_twenty_and_three_stars(self):
        view = GAME.view(play_round(started()), 1)
        self.assertEqual(view["team_score"], 20)
        self.assertEqual(view["stars"]["round"], 3)

    def test_race_each_player_has_their_own_score_and_the_round_has_a_winner(self):
        state = started(style.RACE)
        for number in range(10):
            right = state["current"]["subject"] == "2"  # Only slot 1's guesses are right.
            state = GAME.apply(answer_all(state, right), "next", 1, CARDS)
        view = GAME.view(state, 1)
        self.assertEqual((view["my_score"], view["partner_score"]), (10, 0))
        self.assertEqual(view["round_winner"], "you")
        self.assertEqual(GAME.view(state, 2)["round_winner"], "partner")

    def test_the_round_records_what_it_could_have_been_worth(self):
        state = play_round(started())
        self.assertEqual(state["round_scores"][-1]["possible"], {"1": 10, "2": 10})

    def test_next_round_only_from_a_round_summary(self):
        with self.assertRaises(ActionInvalid):
            GAME.apply(started(), "next_round", 1, CARDS)


class GameEndTests(SimpleTestCase):
    def test_a_perfect_game_with_no_hearts_is_fifty_each_or_a_hundred_together(self):
        # With hearts on top it can reach 60 and 120 (test_who_knows_bet).
        race = GAME.view(play_game(started(style.RACE)), 1)
        self.assertTrue(race["game_over"])
        self.assertEqual(race["totals"], {"mine": 50, "partner": 50})
        self.assertEqual(race["game_winner"], "tie")
        self.assertEqual(race["stars"]["game"], 3)  # 50 of 60.
        team = GAME.view(play_game(started()), 2)
        self.assertEqual(team["team_total"], 100)
        self.assertEqual([r["team"] for r in team["rounds_played"]], [20, 40, 40])

    def test_there_is_no_fourth_round(self):
        with self.assertRaises(ActionInvalid):
            GAME.apply(play_game(started()), "next_round", 1, CARDS)

    def test_play_again_starts_round_one_with_no_repeats(self):
        first = play_game(started(seed=4))
        played = set(first["used"])
        again = GAME.apply(first, "new_game", 2, CARDS, seed=9)
        self.assertEqual((again["round"], again["round_type"], again["phase"]), (1, ABOUT, "answering"))
        self.assertEqual(again["totals"], {"1": 0, "2": 0})
        self.assertEqual(again["team_total"], 0)
        self.assertFalse(set(again["questions"]) & played)

    def test_play_again_only_once_the_game_is_over(self):
        with self.assertRaises(ActionInvalid):
            GAME.apply(play_round(started()), "new_game", 1, CARDS)

    def test_once_a_rounds_bank_runs_out_it_starts_over(self):
        cards = make_cards(per=4)  # About me: 4 easy, so the third game has none fresh.
        state = play_game(started(seed=1, cards=cards), cards=cards)
        state = play_game(GAME.apply(state, "new_game", 1, cards, seed=2), cards=cards)
        state = GAME.apply(state, "new_game", 1, cards, seed=3)
        self.assertEqual(len(state["questions"]), 10)
        self.assertEqual(len(set(state["questions"])), 10)

    def test_a_reset_keeps_the_style_and_what_was_played(self):
        state = play_round(started(style.RACE))
        reset = GAME.apply(state, "reset", 1, CARDS, seed=5)
        self.assertEqual((reset["phase"], reset["style"]), ("choosing", style.RACE))
        self.assertEqual(reset["used"], state["used"])
        self.assertEqual(reset["results"], [])


class ForgetAnswersTests(SimpleTestCase):
    def test_answers_and_guesses_go_points_stay(self):
        state = GAME.apply(answer_all(started()), "next", 1, CARDS)
        state = submit(state, state["current"]["subject"], answer=1)
        forgotten = GAME.forget_answers(state)
        self.assertEqual(forgotten["submissions"], {})
        self.assertTrue(all("picks" not in result for result in forgotten["results"]))
        self.assertEqual([r["points"] for r in forgotten["results"]], [r["points"] for r in state["results"]])


class PlayingAheadTests(SimpleTestCase):
    """Someone who has sent theirs carries on with the round's next
    questions; the other then plays the whole round in one visit."""

    def setUp(self):
        self.game = get_game("who_knows")
        self.cards = [{"key": f"w:{n}", "round": r, "difficulty": d, "category": "Food", "text": f"Q{n}?",
                       "options": ["One", "Two", "Three", "Four"]}
                      for n, (r, d) in enumerate((r, d) for r in ("about", "predict", "rank")
                                                 for d in ("easy", "medium", "hard") for _ in range(7))]
        self.state = self.act(self.game.start(self.cards, seed=5), 1, "start", seed=5)

    def act(self, state, slot, action, **payload):
        seed = payload.pop("seed", None)
        return self.game.apply(state, action, actor_slot=slot, cards=self.cards, payload=payload, seed=seed)

    def send(self, state, slot, question, **more):
        if question["round"] == "about" or "role" in question and question["role"] != "both":
            name = "answer" if question["role"] == "subject" else "guess"
            return self.act(state, slot, "submit", card=question["key"], **{name: 1}, **more)
        if len(question["options"]) == 4 and state["round_type"] == "rank":
            return self.act(state, slot, "submit", card=question["key"], order=[0, 1, 2, 3], prediction=[0, 1, 2, 3])
        return self.act(state, slot, "submit", card=question["key"], answer=1, prediction=1, **more)

    def view(self, state, slot):
        return self.game.view(state, slot, cards=self.cards)

    def question(self, view, ahead=False):
        shown = view["ahead"]["current"] if ahead else view["current"]
        return dict(shown, round="")

    def run_ahead(self, state, slot):
        state = self.send(state, slot, self.question(self.view(state, slot)))
        while self.view(state, slot)["ahead"]:
            state = self.send(state, slot, self.question(self.view(state, slot), ahead=True))
        return state

    def test_one_player_answers_the_round_alone_and_the_other_in_one_visit(self):
        state = self.run_ahead(self.state, 1)
        self.assertEqual((state["phase"], state["index"], len(state["ahead"]["1"])), ("answering", 0, 9))
        self.assertIsNone(self.view(state, 2)["ahead"])  # They have this one to do first.
        self.assertNotIn("ahead", str({k: v for k, v in self.view(state, 2).items() if k != "ahead"}))
        for number in range(10):
            self.assertEqual(state["index"], number)
            state = self.send(state, 2, self.question(self.view(state, 2)))
            self.assertEqual(state["phase"], "reveal")
            state = self.act(state, 2, "next")
        self.assertEqual((state["phase"], state["team"]), ("round_over", 20))
        self.assertEqual(state["ahead"], {"1": {}})

    def test_only_the_next_question_and_only_after_this_one(self):
        later = self.state["questions"][1]
        with self.assertRaises(ActionInvalid):
            self.act(self.state, 1, "submit", card=later, answer=1)
        state = self.send(self.state, 1, self.question(self.view(self.state, 1)))
        with self.assertRaises(ActionInvalid):
            self.act(state, 1, "submit", card=self.state["questions"][4], answer=1)
        with self.assertRaises(ActionInvalid):  # And once only.
            again = self.send(state, 1, self.question(self.view(state, 1), ahead=True))
            self.act(again, 1, "submit", card=later, answer=0, guess=0)

    def test_hearts_sent_ahead_come_out_of_the_same_ten(self):
        state = self.state
        summary = {"team": 0, "scores": {"1": 0, "2": 0}, "possible": {"1": 1, "2": 1}}
        for _ in range(2):
            state = dict(state, phase="round_over", round_scores=[*state["round_scores"], summary])
            state = self.act(state, 1, "next_round", seed=2)
        self.assertEqual(self.view(state, 1)["hearts_left"], 10)
        state = self.send(state, 1, self.question(self.view(state, 1)), hearts=3)
        for hearts in (3, 3):
            state = self.send(state, 1, self.question(self.view(state, 1), ahead=True), hearts=hearts)
        self.assertEqual(self.view(state, 1)["hearts_left"], 1)
        with self.assertRaises(ActionInvalid):
            self.send(state, 1, self.question(self.view(state, 1), ahead=True), hearts=2)

    def test_switching_games_forgets_what_was_sent_ahead(self):
        state = self.run_ahead(self.state, 1)
        self.assertEqual(self.game.forget_answers(state)["ahead"], {})

    def test_a_room_open_from_before_the_update_plays_on(self):
        old = {k: v for k, v in self.state.items() if k not in ("ahead", "hearts_left")}
        state = self.send(old, 1, self.question(self.view(old, 1)))
        self.assertIsNotNone(self.view(state, 1)["ahead"])
        state = self.send(state, 2, self.question(self.view(state, 2)))
        self.assertEqual(self.act(state, 1, "next")["index"], 1)
