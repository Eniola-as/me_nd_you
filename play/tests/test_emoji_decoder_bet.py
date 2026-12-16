"""Emoji Decoder's bet round (owner, 2026-12-13; play.games.bet, played
by play.games.guess_together). Round 3 only: each puzzle opens with a
5-second look (the emoji, its category and word count, no timer), when
you bet 0 to 3 hearts on yourself solving it. The timer starts when the
look ends or once both have bet; no bet is 0. Solved: the puzzle's points
as now plus your hearts; not solved: minus your hearts; the round's score
never below 0. Race: your own 10 hearts, and second place keeps half the
points but gets full hearts. Team up: one shared 10-heart bet, last pick
stands. Hints cost points as now, never hearts. Round 3's most goes from
39 to 49. Pure functions: no database."""

import json

from django.test import SimpleTestCase

from play.games import ActionInvalid
from play.games import bet
from play.games import guess_together as gt
from play.games import play_style as ps

from .test_emoji_decoder import GAME, T0, Play, bank


def bet_round(style="race"):
    return Play(bank(easy=20, medium=20, hard=20), style=style, round_number=3)


class LookTests(SimpleTestCase):
    def test_round_three_opens_each_puzzle_with_a_five_second_look(self):
        play = bet_round()
        view = play.view(1)
        self.assertEqual((view["round"], view["phase"]), (3, "betting"))
        self.assertTrue(view["bet_round"])
        self.assertEqual(view["look_until"], play.now + gt.LOOK_MS)
        self.assertIsNone(view["deadline"])  # No timer yet.
        self.assertEqual(set(view["current"]) >= {"emoji", "category", "words"}, True)
        self.assertNotIn(play.card["answer"], json.dumps(view))
        self.assertEqual((view["hearts_left"], view["my_hearts"]), (bet.HEARTS, 0))

    def test_rounds_one_and_two_have_no_look_and_no_bet(self):
        play = Play(bank(easy=20, medium=20, hard=20))
        self.assertEqual(play.state["phase"], "guessing")
        self.assertFalse(play.view(1)["bet_round"])
        with self.assertRaises(ActionInvalid):
            play.do(1, "bet", hearts=1)

    def test_the_timer_starts_once_both_have_bet(self):
        play = bet_round()
        play.now += 2_000
        play.do(1, "bet", hearts=2)
        self.assertEqual(play.state["phase"], "betting")
        play.do(2, "bet", hearts=1)
        self.assertEqual(play.state["phase"], "guessing")
        self.assertEqual(play.state["deadline"], play.now + play.state["seconds"] * 1000)

    def test_or_when_the_look_ends_and_no_bet_is_zero(self):
        play = bet_round()
        play.do(1, "bet", hearts=2)
        play.settle(gt.LOOK_MS)
        self.assertEqual(play.state["phase"], "guessing")
        self.assertEqual(play.state["deadline"], play.now + play.state["seconds"] * 1000)
        self.assertEqual((play.state["players"]["1"]["hearts"], play.state["players"]["2"]["hearts"]), (2, 0))

    def test_a_bet_after_the_timer_starts_is_refused(self):
        play = bet_round()
        play.settle(gt.LOOK_MS)
        with self.assertRaises(ActionInvalid):
            play.do(1, "bet", hearts=1)

    def test_no_guess_during_the_look(self):
        play = bet_round()
        with self.assertRaises(ActionInvalid):
            play.solve(1)

    def test_an_away_player_bets_zero(self):
        play = bet_round()
        play.state = GAME.apply(play.state, "bet", 1, play.cards, payload={"card": play.state["current"]["key"],
                                "hearts": 3}, now=play.now, present={"1"})
        self.assertEqual(play.state["phase"], "guessing")  # Nobody else to wait for.
        play.do(2, "give_up")
        play.solve(1)
        self.assertEqual(play.state["results"][-1]["hearts"], {"1": 3, "2": 0})

    def test_a_long_look_with_nobody_there_waits_on_ready(self):
        play = bet_round()
        play.settle(gt.LOOK_MS + ps.AWAY_AFTER_MS + 1)
        self.assertEqual(play.state["phase"], "ready")
        play.do(1, "ready")
        play.do(2, "ready")
        self.assertEqual(play.state["phase"], "betting")  # A fresh look.


class BudgetTests(SimpleTestCase):
    def test_four_hearts_is_refused(self):
        with self.assertRaises(ActionInvalid):
            bet_round().do(1, "bet", hearts=4)

    def test_the_budget_cant_be_overspent(self):
        play = bet_round()
        for _ in range(3):
            play.do(1, "bet", hearts=3)
            play.do(2, "bet", hearts=0)
            play.end_puzzle()
        self.assertEqual(play.state["hearts_left"]["1"], 1)
        with self.assertRaises(ActionInvalid):
            play.do(1, "bet", hearts=2)
        play.do(1, "bet", hearts=1)

    def test_race_one_pick_each(self):
        play = bet_round()
        play.do(1, "bet", hearts=1)
        with self.assertRaises(ActionInvalid):
            play.do(1, "bet", hearts=3)

    def test_a_skipped_puzzle_refunds_its_hearts(self):
        play = bet_round()
        play.do(1, "bet", hearts=3)
        cards = [card for card in play.cards if card["key"] != play.state["current"]["key"]]
        play.state = GAME.settle(play.state, cards, now=play.now + gt.LOOK_MS)  # Taken out of the bank.
        self.assertEqual(play.state["index"], 1)
        self.assertEqual(play.state["phase"], "betting")
        self.assertEqual(play.state["hearts_left"], {"1": 10, "2": 10})
        self.assertEqual(play.state["results"], [])


class RaceScoringTests(SimpleTestCase):
    def test_solved_adds_points_and_hearts_and_they_land_at_the_reveal(self):
        play = bet_round()
        points = play.state["current"]["points"]
        play.do(1, "bet", hearts=3)
        play.do(2, "bet", hearts=2)
        play.solve(1)
        self.assertEqual(play.state["scores"], {"1": 0, "2": 0})  # Nothing shows before the reveal.
        play.do(2, "give_up")
        self.assertEqual(play.state["phase"], "reveal")
        self.assertEqual(play.state["scores"], {"1": points + 3, "2": 0})  # Ben: -2, floored.
        self.assertEqual(play.state["hearts_left"], {"1": 7, "2": 8})

    def test_second_place_keeps_half_the_points_but_gets_full_hearts(self):
        play = bet_round()
        points = play.state["current"]["points"]
        play.do(1, "bet", hearts=1)
        play.do(2, "bet", hearts=3)
        play.solve(1)
        play.solve(2)
        result = play.state["results"][-1]
        self.assertEqual(result["points"]["2"], ps.award(points, place=2))
        self.assertEqual(result["change"]["2"], ps.award(points, place=2) + 3)

    def test_the_round_score_floors_at_zero(self):
        play = bet_round()
        play.do(1, "bet", hearts=3)
        play.do(2, "bet", hearts=0)
        play.end_puzzle()
        self.assertEqual(play.state["scores"]["1"], 0)
        totals = play.state["totals"]["1"]
        play.do(1, "bet", hearts=0)
        play.do(2, "bet", hearts=0)
        play.solve(1)
        play.do(2, "give_up")
        self.assertEqual(play.state["scores"]["1"], play.state["results"][-1]["points"]["1"])
        self.assertEqual(play.state["totals"]["1"], totals + play.state["scores"]["1"])

    def test_a_hint_costs_points_not_hearts(self):
        play = bet_round()
        points = play.state["current"]["points"]
        play.do(1, "bet", hearts=2)
        play.do(2, "bet", hearts=0)
        play.do(1, "hint")
        play.solve(1)
        play.do(2, "give_up")
        self.assertEqual(play.state["results"][-1]["change"]["1"],
                         ps.award(points, hint_cost=GAME.hint_cost(3)) + 2)
        self.assertEqual(play.state["hearts_left"]["1"], 8)

    def test_the_other_players_hearts_never_show_before_the_reveal(self):
        play = bet_round()
        before = play.view(2)
        play.do(1, "bet", hearts=3)
        after = play.view(2)
        self.assertEqual(dict(before, partner_bet=None), dict(after, partner_bet=None))
        self.assertTrue(after["partner_bet"])
        play.do(2, "bet", hearts=1)
        self.assertNotIn("hearts", json.dumps(play.view(2)["partner"]))
        self.assertEqual(play.view(2)["my_hearts"], 1)
        play.solve(1)
        play.do(2, "give_up")
        outcome = play.view(2)["outcome"]
        self.assertEqual((outcome["my_hearts"], outcome["partner_hearts"]), (1, 3))


class TeamUpTests(SimpleTestCase):
    def test_one_shared_bet_and_the_last_pick_stands(self):
        play = bet_round("team")
        play.do(1, "bet", hearts=3)
        self.assertEqual(play.view(2)["my_hearts"], 3)  # Shared: both see it.
        play.do(2, "bet", hearts=1)
        self.assertEqual(play.state["phase"], "guessing")
        points = play.state["current"]["points"]
        play.solve(2)
        self.assertEqual(play.state["team"], points + 1)
        self.assertEqual(play.state["hearts_left"], {"team": 9})

    def test_a_miss_costs_the_team(self):
        play = bet_round("team")
        play.do(1, "bet", hearts=3)
        play.do(2, "bet", hearts=3)
        play.end_puzzle()
        self.assertEqual(play.state["team"], 0)
        self.assertEqual(play.state["hearts_left"], {"team": 7})


class MaximumTests(SimpleTestCase):
    def test_round_three_is_worth_forty_nine(self):
        play = bet_round("team")
        self.assertEqual(sum(play.state["possible"]), 39)
        play.finish_round()
        self.assertEqual(play.state["round_scores"][-1]["possible"], 49)

    def test_stars_count_against_forty_nine(self):
        play = bet_round()
        while play.state["phase"] != "round_over":
            play.do(1, "bet", hearts=0)
            play.do(2, "bet", hearts=0)
            play.solve(1)
            play.do(2, "give_up")
            play.do(1, "next")
            play.do(2, "next")
        self.assertEqual(play.state["scores"]["1"], 39)
        self.assertEqual(play.view(1)["stars"]["round"], ps.stars(39, 49))
