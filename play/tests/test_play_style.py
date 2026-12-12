"""The play-style layer on its own (owner, 2026-11-28): Race and Team up
scoring, the full/half rule, the double final item, streaks, "So close!"
and each game's default style. No game in particular: the next game that
plugs into the layer reuses these."""

from django.test import SimpleTestCase

from play.games import get_game
from play.games import play_style as style


class AwardTests(SimpleTestCase):
    def test_full_points_for_the_first_and_half_rounded_up_for_the_second(self):
        self.assertEqual([style.award(base) for base in (2, 3, 4)], [2, 3, 4])
        self.assertEqual([style.award(base, place=2) for base in (2, 3, 4)], [1, 2, 2])  # 3 / 2 rounds up to 2.

    def test_the_final_item_is_worth_double_for_everyone(self):
        self.assertEqual([style.award(base, final=True) for base in (2, 3, 4)], [4, 6, 8])
        self.assertEqual([style.award(base, place=2, final=True) for base in (2, 3, 4)], [2, 3, 4])

    def test_the_hint_cost_comes_off_last_and_a_correct_answer_scores_at_least_one(self):
        self.assertEqual(style.award(3, hint_cost=1), 2)
        self.assertEqual(style.award(2, hint_cost=2), 1)  # 0 would be less than 1.
        self.assertEqual(style.award(3, place=2, hint_cost=2), 1)  # Half of 3 is 2, minus 2: still 1.
        self.assertEqual(style.award(4, final=True, hint_cost=2), 6)  # 8 - 2.
        self.assertEqual(style.award(3, place=2, final=True, hint_cost=1), 2)  # 6 / 2 - 1.

    def test_the_owners_worked_examples(self):
        # Hard final (4 x 2 = 8), hint 2: first 8 - 2 = 6; second ceil(8 / 2) - 2 = 2.
        self.assertEqual(style.award(4, place=1, final=True, hint_cost=2), 6)
        self.assertEqual(style.award(4, place=2, final=True, hint_cost=2), 2)
        # Easy final in round 2 (2 x 2 = 4), hint 2: first 4 - 2 = 2; second ceil(4 / 2) - 2 = 0, so 1.
        self.assertEqual(style.award(2, place=1, final=True, hint_cost=2), 2)
        self.assertEqual(style.award(2, place=2, final=True, hint_cost=2), 1)

    def test_the_last_item_of_a_round_is_the_final_one(self):
        self.assertEqual([style.is_final(index, 10) for index in (0, 8, 9)], [False, False, True])
        self.assertFalse(style.is_final(0, 0))


class StreakTests(SimpleTestCase):
    def test_three_in_a_row_shows_the_fire_and_a_miss_starts_again(self):
        streak = 0
        seen = []
        for solved in (True, True, True, True, False, True):
            streak = style.streak_after(streak, solved)
            seen.append((streak, style.on_fire(streak)))
        self.assertEqual(seen, [(1, False), (2, False), (3, True), (4, True), (0, False), (1, False)])


class CloseTests(SimpleTestCase):
    def test_exactly_one_letter_added_removed_swapped_or_changed(self):
        for guess in ["jollofric", "jollofricee", "jolloffrice", "ojllofrice", "jollofrcie", "jollofrica",
                      "jolofrice"]:
            with self.subTest(guess):
                self.assertTrue(style.one_edit(guess, "jollofrice"))
        for guess in ["jollofrice", "jollof", "jolofrise", "jolofrrice", "xollofrica", "ricejollof", "ojllofrcie",
                      ""]:
            with self.subTest(guess):
                self.assertFalse(style.one_edit(guess, "jollofrice"))

    def test_only_for_answers_of_five_letters_or_more(self):
        self.assertTrue(style.is_close("lagoz", ["lagos"]))
        self.assertFalse(style.is_close("eco", ["eko"]))  # 3 letters: too short to say "close".
        self.assertTrue(style.is_close("lago", ["eko", "lagos"]))  # Any accepted form will do.
        self.assertFalse(style.is_close("lagos", ["lagos"]))  # That's correct, not close.

    def test_the_limits(self):
        self.assertEqual((style.CLOSE_LIMIT, style.CLOSE_MIN_LENGTH), (3, 5))


class RoundTests(SimpleTestCase):
    def test_a_game_is_three_rounds(self):
        self.assertEqual(style.ROUNDS_PER_GAME, 3)

    def test_the_winner_or_a_tie(self):
        self.assertEqual(style.leader({"1": 5, "2": 3}), "1")
        self.assertEqual(style.leader({"1": 2, "2": 9}), "2")
        self.assertIsNone(style.leader({"1": 4, "2": 4}))

    def test_seen_from_each_side(self):
        self.assertEqual([style.relative(slot, 1) for slot in ("1", "2", None)], ["you", "partner", None])
        self.assertEqual([style.relative(slot, 2) for slot in ("1", "2", None)], ["partner", "you", None])


class DefaultTests(SimpleTestCase):
    def test_the_two_styles_and_emoji_decoders_default(self):
        self.assertEqual(style.STYLES, ("race", "team"))
        self.assertEqual(style.LABELS, {"race": "Race", "team": "Team up"})
        self.assertEqual(get_game("emoji_decoder").default_style, style.RACE)

    def test_only_games_on_the_layer_have_a_style(self):
        for key in ("questions", "answer_reveal", "pick_reveal", "truth_or_dare", "challenge_turns", "mixed_turns"):
            with self.subTest(key):
                self.assertIsNone(getattr(get_game(key), "default_style", None))


class StyleStepTests(SimpleTestCase):
    """The "choose style" step every game on the layer shares (Who Knows
    Who Best, CP3): who picked, and a change after a Reset shown to the
    other player."""

    def state(self, style_="race", previous=None):
        return {"style": style_, "style_by": None, "previous_style": previous, "style_notice": None}

    def test_a_pick_records_the_style_and_who_picked_it(self):
        picked = style.pick_style(self.state(), "2", "team")
        self.assertEqual((picked["style"], picked["style_by"], picked["style_notice"]), ("team", "2", None))

    def test_an_unknown_style_is_refused(self):
        from play.games import ActionInvalid

        with self.assertRaises(ActionInvalid):
            style.pick_style(self.state(), "1", "solo")

    def test_after_a_reset_a_change_is_a_notice_for_the_other_player(self):
        picked = style.pick_style(self.state(previous="race"), "1", "team")
        self.assertEqual(picked["style_notice"], {"by": "1", "style": "team"})
        self.assertIsNone(style.pick_style(self.state(previous="race"), "1", "race")["style_notice"])
        self.assertEqual(style.style_view(picked, 2, "race")["style_notice"], {"style": "team"})
        self.assertIsNone(style.style_view(picked, 1, "race")["style_notice"])

    def test_the_view(self):
        picked = style.pick_style(self.state(), "1", "team")
        self.assertEqual(style.style_view(picked, 2, "race"),
                         {"style": "team", "styles": ["race", "team"], "default_style": "race",
                          "style_by": "partner", "style_notice": None})
