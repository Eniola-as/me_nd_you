"""The bet round's rules (play.games.bet; owner, 2026-12-13, the Claude
Doc "Who Knows Who Best: the bet round"): round 3 only, 10 hearts a
round, 0 to 3 on one question; a right answer adds its points and the
hearts, a wrong one takes the hearts away; the round's score never drops
below 0; the final question's double is for points only. Pure functions."""

from django.test import SimpleTestCase

from play.games import ActionInvalid
from play.games import bet


class ValidateBetTests(SimpleTestCase):
    def test_zero_to_three_within_what_is_left(self):
        for hearts in (0, 1, 2, 3):
            with self.subTest(hearts):
                self.assertEqual(bet.validate_bet(hearts, bet.HEARTS), hearts)

    def test_four_hearts_is_refused(self):
        with self.assertRaises(ActionInvalid):
            bet.validate_bet(4, bet.HEARTS)

    def test_the_budget_cant_be_overspent(self):
        with self.assertRaises(ActionInvalid):
            bet.validate_bet(3, 2)
        self.assertEqual(bet.validate_bet(2, 2), 2)
        self.assertEqual(bet.validate_bet(0, 0), 0)  # Nothing left: 0 still goes.

    def test_anything_but_a_whole_number_is_refused(self):
        for bad in (-1, "2", 1.5, None, True, [1]):
            with self.subTest(bad):
                with self.assertRaises(ActionInvalid):
                    bet.validate_bet(bad, bet.HEARTS)


class SettleTests(SimpleTestCase):
    def test_right_adds_the_points_and_the_hearts(self):
        self.assertEqual(bet.settle(True, 2, 3, final=False), 5)

    def test_wrong_takes_the_hearts_away(self):
        self.assertEqual(bet.settle(False, 2, 3, final=False), -3)
        self.assertEqual(bet.settle(False, 2, 0, final=False), 0)

    def test_the_final_double_is_for_points_only(self):
        self.assertEqual(bet.settle(True, 3, 2, final=True), 3 * 2 + 2)
        self.assertEqual(bet.settle(False, 3, 2, final=True), -2)

    def test_hearts_outside_the_rules_are_refused(self):
        with self.assertRaises(ValueError):
            bet.settle(True, 2, 4, final=False)


class FloorTests(SimpleTestCase):
    def test_the_round_score_never_drops_below_zero(self):
        self.assertEqual(bet.floor_round(-3), 0)
        self.assertEqual(bet.floor_round(0), 0)
        self.assertEqual(bet.floor_round(7), 7)

    def test_a_round_settled_question_by_question_floors_at_zero(self):
        score = 0
        for change in (bet.settle(False, 1, 3, False), bet.settle(True, 1, 0, False)):
            score = bet.floor_round(score + change)
        self.assertEqual(score, 1)  # The miss at 0 cost nothing; the right answer still counts.


class RoundTests(SimpleTestCase):
    def test_only_round_three_is_the_bet_round(self):
        self.assertEqual([bet.is_bet_round(n) for n in (1, 2, 3)], [False, False, True])

    def test_the_labels_on_the_how_sure_picker(self):
        self.assertEqual(bet.LABELS, {1: "Just a guess", 2: "Pretty sure", 3: "I know this one"})
