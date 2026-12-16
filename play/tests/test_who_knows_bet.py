"""Who Knows Who Best's bet round (owner, 2026-12-13; play.games.bet).
Round 3 is Predict My Answer (the rounds are now About me, Rank It,
Predict), so it is choice questions only. Each player has 10 hearts and
puts 0 to 3 on each guess, in the same submission as the answer and the
prediction. Race: each player's hearts and score are their own. Team up:
each bets their own, and every win and loss goes to the shared score.
Hearts sit on top of the 50 cap: 60 a player, 120 in Team up. Perfect
round counts question points only. Pure functions: no database."""

import json

from django.test import SimpleTestCase

from game.who_knows import ABOUT, PREDICT, RANK, ROUND_KEYS
from play.games import ActionInvalid
from play.games import bet
from play.games import play_style as style
from play.games import who_knows_scoring as wk

from .test_who_knows_game import CARDS, GAME, answer_all, play_round, started, submit


def bet_round(style_=None, seed=7):
    state = started(style_, seed=seed)
    for _ in range(2):
        state = GAME.apply(play_round(state), "next_round", 1, CARDS, seed=3)
    return state


def right(state, slot, hearts=None, wrong=False, cards=CARDS):
    """Slot 1 answers 0 and predicts 1; slot 2 answers 1 and predicts 0
    (both right), or both predict 2 (both wrong)."""
    payload = {"answer": 0 if slot == "1" else 1, "prediction": 2 if wrong else (1 if slot == "1" else 0)}
    if hearts is not None:
        payload["hearts"] = hearts
    return submit(state, slot, cards, **payload)


def both(state, hearts=(None, None), wrong=False):
    state = right(state, "1", hearts[0], wrong)
    state = right(state, "2", hearts[1], wrong)
    return GAME.apply(state, "next", 1, CARDS)


class RoundOrderTests(SimpleTestCase):
    def test_the_rounds_are_about_me_rank_it_then_predict(self):
        self.assertEqual(ROUND_KEYS, [ABOUT, RANK, PREDICT])
        state = bet_round()
        self.assertEqual((state["round"], state["round_type"]), (3, PREDICT))

    def test_the_bet_round_has_no_rank_it(self):
        state = bet_round()
        self.assertTrue(all(GAME.card(CARDS, key)["round"] == PREDICT for key in state["questions"]))


class BetTests(SimpleTestCase):
    def test_each_player_starts_round_three_with_ten_hearts(self):
        state = bet_round()
        self.assertEqual(state["hearts_left"], {"1": 10, "2": 10})
        view = GAME.view(state, 1)
        self.assertTrue(view["bet_round"])
        self.assertEqual((view["hearts_left"], view["hearts_most"]), (10, bet.MOST))
        self.assertEqual(view["hearts_labels"], {"1": "Just a guess", "2": "Pretty sure", "3": "I know this one"})

    def test_rounds_one_and_two_take_no_bet(self):
        state = started()
        self.assertFalse(GAME.view(state, 1)["bet_round"])
        with self.assertRaises(ActionInvalid):
            submit(state, state["current"]["subject"], answer=0, hearts=1)

    def test_four_hearts_is_refused(self):
        with self.assertRaises(ActionInvalid):
            right(bet_round(), "1", hearts=4)

    def test_the_budget_cant_be_overspent(self):
        state = bet_round()
        for _ in range(3):
            state = both(state, hearts=(3, 0))
        self.assertEqual(state["hearts_left"]["1"], 1)
        with self.assertRaises(ActionInvalid):
            right(state, "1", hearts=2)
        state = right(state, "1", hearts=1)  # What's left still goes.

    def test_no_bet_counts_as_zero(self):
        state = right(right(bet_round(), "1"), "2")
        self.assertEqual(state["results"][-1]["hearts"], {"1": 0, "2": 0})
        self.assertEqual(state["hearts_left"], {"1": 10, "2": 10})

    def test_right_adds_points_and_hearts_wrong_takes_hearts(self):
        state = bet_round(style.RACE)  # Easy first: 1 point.
        state = both(state, hearts=(3, 2))
        self.assertEqual(state["scores"], {"1": 4, "2": 3})
        state = both(state, hearts=(1, 2), wrong=True)
        self.assertEqual(state["scores"], {"1": 3, "2": 1})
        self.assertEqual(state["hearts_left"], {"1": 6, "2": 6})
        self.assertEqual(state["totals"]["1"], 10 + 20 + 3)  # Rounds 1 and 2 perfect.

    def test_the_round_score_floors_at_zero(self):
        state = both(bet_round(style.RACE), hearts=(3, 0), wrong=True)
        self.assertEqual(state["scores"], {"1": 0, "2": 0})
        self.assertEqual(state["totals"]["1"], 30)  # Earlier rounds are never touched.
        state = both(state, hearts=(0, 0))
        self.assertEqual(state["scores"]["1"], 1)

    def test_a_repeated_submission_scores_once(self):
        state = right(bet_round(), "1", hearts=3)
        with self.assertRaises(ActionInvalid):
            right(state, "1", hearts=3)
        state = right(state, "2", hearts=0)
        self.assertEqual(state["hearts_left"]["1"], 7)
        with self.assertRaises(ActionInvalid):
            right(state, "1", hearts=3)
        self.assertEqual(state["hearts_left"]["1"], 7)

    def test_a_bet_that_never_settles_goes_back(self):
        # Switching games drops the submission on screen: its hearts weren't spent.
        state = right(bet_round(), "1", hearts=3)
        state = GAME.forget_answers(state)
        self.assertEqual(state["hearts_left"]["1"], 10)
        self.assertEqual(GAME.view(state, 1)["hearts_left"], 10)

    def test_a_skipped_question_refunds_its_hearts(self):
        # A question taken out of the bank is skipped when its turn comes:
        # a bet left on it (switching games) went back, and the next one
        # starts with the full budget left.
        state = both(bet_round(), hearts=(3, 1))
        self.assertEqual(state["hearts_left"], {"1": 7, "2": 9})
        state = right(state, "1", hearts=2)
        state = GAME.forget_answers(state)
        skipped, upcoming = state["questions"][state["index"] + 1], state["questions"][state["index"] + 2]
        cards = [card for card in CARDS if card["key"] != skipped]
        state = GAME.apply(right(right(state, "1", hearts=0, cards=cards), "2", hearts=0, cards=cards),
                           "next", 1, cards)
        self.assertEqual(state["current"]["key"], upcoming)
        self.assertEqual(state["hearts_left"], {"1": 7, "2": 9})
        self.assertEqual(GAME.view(state, 1)["hearts_left"], 7)

    def test_leftover_hearts_are_worth_nothing(self):
        state = play_round(bet_round(style.RACE))
        self.assertEqual(state["scores"], {"1": 20, "2": 20})
        self.assertEqual(state["hearts_left"], {"1": 10, "2": 10})


class HiddenBetTests(SimpleTestCase):
    def test_the_partners_bet_is_hidden_before_the_reveal(self):
        state = bet_round()
        after = right(state, "1", hearts=3)
        a, b = GAME.view(state, 2), GAME.view(after, 2)
        self.assertEqual(dict(a, partner_done=None), dict(b, partner_done=None))
        self.assertNotIn("hearts", json.dumps(b["mine"] or {}))
        self.assertEqual(GAME.view(after, 1)["mine"]["hearts"], 3)
        self.assertEqual(GAME.view(after, 1)["hearts_left"], 7)  # Your own, counting this bet.
        self.assertEqual(GAME.view(after, 2)["hearts_left"], 10)

    def test_both_bets_show_at_the_reveal(self):
        state = right(right(bet_round(), "1", hearts=3), "2", hearts=1, wrong=True)
        outcome = GAME.view(state, 2)["outcome"]
        self.assertEqual((outcome["my_hearts"], outcome["partner_hearts"]), (1, 3))
        self.assertEqual((outcome["my_change"], outcome["partner_change"]), (-1, 4))


class TeamUpTests(SimpleTestCase):
    def test_each_bets_their_own_and_the_score_is_shared(self):
        state = both(bet_round(), hearts=(3, 0))
        self.assertEqual(state["team"], 1 + 3 + 1)
        self.assertEqual(state["hearts_left"], {"1": 7, "2": 10})
        state = both(state, hearts=(0, 3), wrong=True)
        self.assertEqual(state["team"], 2)
        state = both(state, hearts=(3, 3), wrong=True)
        self.assertEqual(state["team"], 0)  # Floored.


class MaximumTests(SimpleTestCase):
    def perfect(self, style_):
        state = bet_round(style_)
        plan = [3, 3, 3, 1, 0, 0, 0, 0, 0, 0]
        for hearts in plan:
            state = both(state, hearts=(hearts, hearts))
        return state

    def test_sixty_a_player_and_a_hundred_and_twenty_together(self):
        race = GAME.view(self.perfect(style.RACE), 1)
        self.assertEqual(race["totals"], {"mine": 60, "partner": 60})
        self.assertEqual(race["stars"], {"round": 3, "game": 3})
        team = GAME.view(self.perfect(style.TEAM), 1)
        self.assertEqual(team["team_total"], 120)
        self.assertEqual([r["team"] for r in team["rounds_played"]], [20, 40, 60])
        self.assertEqual(wk.most(PREDICT), 20)
        self.assertEqual(wk.most(PREDICT, bet=True), 30)
        self.assertEqual(wk.game_most(style.TEAM), 120)

    def test_round_three_stars_use_its_own_maximum(self):
        state = play_round(bet_round(style.RACE))  # 20 of 30, no hearts used.
        self.assertEqual(state["round_scores"][-1]["possible"], {"1": 30, "2": 30})
        self.assertEqual(GAME.view(state, 1)["stars"]["round"], style.stars(20, 30))


class PerfectRoundTests(SimpleTestCase):
    def test_a_right_guess_with_no_hearts_keeps_perfect_round(self):
        state = play_round(bet_round())
        self.assertIn(wk.PERFECT_ROUND, wk.badges_earned(state["results"]))

    def test_hearts_never_decide_it(self):
        state = bet_round()
        state = both(state, hearts=(3, 3), wrong=True)
        state = play_round(state)
        self.assertNotIn(wk.PERFECT_ROUND, wk.badges_earned(state["results"]))


class NewGameTests(SimpleTestCase):
    def test_hearts_reset_for_each_bet_round(self):
        state = both(bet_round(), hearts=(3, 3))
        state = GAME.apply(play_round(state), "new_game", 1, CARDS, seed=9)
        self.assertFalse(GAME.view(state, 1)["bet_round"])
        state = GAME.apply(play_round(state), "next_round", 1, CARDS, seed=3)
        state = GAME.apply(play_round(state), "next_round", 1, CARDS, seed=3)
        self.assertEqual(state["hearts_left"], {"1": 10, "2": 10})


class EarlierRoundsTests(SimpleTestCase):
    def test_round_two_is_rank_it_with_no_hearts(self):
        state = GAME.apply(play_round(started()), "next_round", 1, CARDS, seed=3)
        self.assertEqual(state["round_type"], RANK)
        self.assertFalse(GAME.view(state, 1)["bet_round"])
        self.assertIsNone(GAME.view(state, 1)["hearts_left"])
        state = answer_all(state)
        self.assertNotIn("hearts", state["results"][-1])
