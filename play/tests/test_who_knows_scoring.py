"""Who Knows Who Best's scoring on its own (docs/WHO_KNOWS_PLAN.md §2 and
§4): About me (the spotlight), Predict My Answer and Rank It, the Daily-
answer questions, Race and Team up totals, the maximum (owner, 12 Dec: 50
a player, 100 for Team up), stars, solved and badges. Pure functions."""

from django.test import SimpleTestCase

from game.who_knows import ABOUT, PREDICT, RANK, ROUND_KEYS
from play.games import play_style as style
from play.games import who_knows_scoring as wk


class PointsTests(SimpleTestCase):
    def test_easy_medium_and_hard_are_worth_one_two_and_three(self):
        self.assertEqual([wk.points("easy"), wk.points("medium"), wk.points("hard")], [1, 2, 3])

    def test_an_unknown_difficulty_is_refused(self):
        with self.assertRaises(ValueError):
            wk.points("extreme")


class AboutMeTests(SimpleTestCase):
    def test_the_guesser_scores_the_questions_points_when_the_guess_is_the_subjects_answer(self):
        result = wk.score_about("hard", subject="1", answer="b", guess="b")
        self.assertEqual(result["points"], {"1": 0, "2": 3})
        self.assertEqual(result["right"], {"2": True})

    def test_a_wrong_guess_scores_nothing(self):
        result = wk.score_about("medium", subject="2", answer="a", guess="c")
        self.assertEqual(result["points"], {"1": 0, "2": 0})
        self.assertEqual(result["right"], {"1": False})

    def test_the_subject_never_scores_on_their_own_question(self):
        for difficulty in ("easy", "medium", "hard"):
            self.assertEqual(wk.score_about(difficulty, subject="1", answer="a", guess="a")["points"]["1"], 0)

    def test_the_result_keeps_what_the_scoreboard_needs(self):
        result = wk.score_about("easy", subject="2", answer="a", guess="a")
        self.assertEqual((result["round"], result["difficulty"], result["subject"]), (ABOUT, "easy", "2"))

    def test_the_subject_must_be_one_of_the_two_slots(self):
        with self.assertRaises(ValueError):
            wk.score_about("easy", subject="3", answer="a", guess="a")


class SpotlightTests(SimpleTestCase):
    def test_the_subjects_alternate_from_the_first(self):
        self.assertEqual(wk.spotlight_subjects("2"), ["2", "1"] * 5)
        self.assertEqual(wk.spotlight_subjects("1"), ["1", "2"] * 5)

    def test_each_subject_gets_one_easy_three_medium_and_one_hard(self):
        self.assertEqual(wk.SUBJECT_MIX, {"easy": 1, "medium": 3, "hard": 1})
        self.assertEqual({d: n * 2 for d, n in wk.SUBJECT_MIX.items()}, wk.ROUND_MIX[ABOUT])


class DailyAnswerTests(SimpleTestCase):
    def test_got_it_scores_two_for_the_guesser(self):
        result = wk.score_daily(subject="1", got_it=True)
        self.assertEqual(result["points"], {"1": 0, "2": 2})
        self.assertEqual(result["right"], {"2": True})
        self.assertEqual((result["round"], result["difficulty"], result["daily"]), (ABOUT, "medium", True))

    def test_not_quite_scores_nothing(self):
        result = wk.score_daily(subject="2", got_it=False)
        self.assertEqual(result["points"], {"1": 0, "2": 0})
        self.assertEqual(result["right"], {"1": False})

    def test_a_guess_that_matches_after_normalising_counts_without_a_tap(self):
        self.assertTrue(wk.daily_matches("  the Maldives!", "Maldives"))
        self.assertTrue(wk.daily_matches("Aso-ebi", "aso ebi"))
        self.assertFalse(wk.daily_matches("Bali", "Maldives"))

    def test_an_empty_guess_never_matches(self):
        self.assertFalse(wk.daily_matches("", ""))
        self.assertFalse(wk.daily_matches("!!", "?"))


class PredictTests(SimpleTestCase):
    def test_each_player_scores_when_their_prediction_is_the_others_own_answer(self):
        result = wk.score_predict("medium", answers={"1": "a", "2": "b"}, predictions={"1": "b", "2": "a"})
        self.assertEqual(result["points"], {"1": 2, "2": 2})
        self.assertEqual(result["right"], {"1": True, "2": True})

    def test_one_right_and_one_wrong(self):
        result = wk.score_predict("hard", answers={"1": "a", "2": "b"}, predictions={"1": "b", "2": "c"})
        self.assertEqual(result["points"], {"1": 3, "2": 0})
        self.assertEqual(result["right"], {"1": True, "2": False})

    def test_predicting_your_own_answer_scores_nothing_unless_it_is_theirs_too(self):
        result = wk.score_predict("easy", answers={"1": "a", "2": "b"}, predictions={"1": "a", "2": "b"})
        self.assertEqual(result["points"], {"1": 0, "2": 0})
        same = wk.score_predict("easy", answers={"1": "a", "2": "a"}, predictions={"1": "a", "2": "a"})
        self.assertEqual(same["points"], {"1": 1, "2": 1})

    def test_both_answers_and_both_predictions_are_needed(self):
        with self.assertRaises(ValueError):
            wk.score_predict("easy", answers={"1": "a"}, predictions={"1": "b", "2": "a"})
        with self.assertRaises(ValueError):
            wk.score_predict("easy", answers={"1": "a", "2": "b"}, predictions={"2": "a"})


class RankItTests(SimpleTestCase):
    ORDER = ["w", "x", "y", "z"]

    def rank(self, difficulty, predicted):
        return wk.score_rank(difficulty, orders={"1": ["a", "b", "c", "d"], "2": self.ORDER},
                             predictions={"1": predicted, "2": ["d", "c", "b", "a"]})

    def test_the_exact_order_scores_the_full_points(self):
        self.assertEqual([self.rank(d, self.ORDER)["points"]["1"] for d in ("easy", "medium", "hard")], [1, 2, 3])

    def test_only_their_top_pick_scores_half_rounded_up(self):
        top_only = ["w", "y", "x", "z"]
        self.assertEqual([self.rank(d, top_only)["points"]["1"] for d in ("easy", "medium", "hard")], [1, 1, 2])

    def test_anything_else_scores_nothing_even_with_three_in_place(self):
        self.assertEqual(self.rank("hard", ["x", "w", "y", "z"])["points"]["1"], 0)

    def test_exact_marks_only_the_whole_order(self):
        self.assertEqual(self.rank("hard", self.ORDER)["exact"], {"1": True, "2": False})
        self.assertEqual(self.rank("hard", ["w", "y", "x", "z"])["exact"], {"1": False, "2": False})

    def test_any_points_count_as_right(self):
        self.assertEqual(self.rank("medium", ["w", "y", "x", "z"])["right"], {"1": True, "2": False})
        self.assertEqual(self.rank("medium", ["x", "w", "y", "z"])["right"], {"1": False, "2": False})

    def test_both_can_score_on_the_same_list(self):
        result = wk.score_rank("hard", orders={"1": ["a", "b", "c", "d"], "2": ["w", "x", "y", "z"]},
                               predictions={"1": ["w", "x", "y", "z"], "2": ["a", "c", "b", "d"]})
        self.assertEqual(result["points"], {"1": 3, "2": 2})

    def test_an_order_must_have_all_four_items_once(self):
        with self.assertRaises(ValueError):
            wk.score_rank("easy", orders={"1": ["a", "b", "c"], "2": self.ORDER},
                          predictions={"1": self.ORDER, "2": ["a", "b", "c", "d"]})
        with self.assertRaises(ValueError):
            wk.score_rank("easy", orders={"1": ["a", "b", "c", "d"], "2": self.ORDER},
                          predictions={"1": ["w", "w", "y", "z"], "2": ["a", "b", "c", "d"]})


class MaximumTests(SimpleTestCase):
    """The owner's answer of 12 Dec: 50 a player, 100 for Team up, in
    question points; the bet round's hearts on top make 60 and 120 (owner,
    2026-12-13; test_who_knows_bet)."""

    def test_each_players_most_per_round(self):
        self.assertEqual({r: wk.most(r) for r in ROUND_KEYS}, {ABOUT: 10, PREDICT: 20, RANK: 20})

    def test_team_ups_most_per_round_is_both_players_together(self):
        self.assertEqual({r: wk.most(r, style.TEAM) for r in ROUND_KEYS}, {ABOUT: 20, PREDICT: 40, RANK: 40})

    def test_the_game(self):
        self.assertEqual(wk.game_most(), 60)
        self.assertEqual(wk.game_most(style.RACE), 60)
        self.assertEqual(wk.game_most(style.TEAM), 120)
        self.assertEqual(sum(wk.most(r) for r in ROUND_KEYS), 50)  # Question points alone.

    def test_every_round_is_ten_questions_worth_twenty(self):
        for round_ in ROUND_KEYS:
            mix = wk.ROUND_MIX[round_]
            self.assertEqual(sum(mix.values()), 10)
            self.assertEqual(sum(wk.points(d) * n for d, n in mix.items()), 20)

    def test_a_perfect_about_me_round_reaches_exactly_ten_each(self):
        results = []
        for subject, difficulty in zip(wk.spotlight_subjects("1"),
                                       ["easy", "easy", "medium", "medium", "medium", "medium",
                                        "medium", "medium", "hard", "hard"]):
            results.append(wk.score_about(difficulty, subject=subject, answer="a", guess="a"))
        self.assertEqual(wk.totals(results), {"1": 10, "2": 10})

    def test_a_perfect_game_reaches_fifty_each_and_a_hundred_together(self):
        results = self.perfect_game()
        self.assertEqual(wk.totals(results), {"1": 50, "2": 50})
        self.assertEqual(wk.team_score(wk.totals(results)), 100)

    @staticmethod
    def perfect_game():
        results = []
        about = ["easy", "easy", "medium", "medium", "medium", "medium", "medium", "medium", "hard", "hard"]
        for subject, difficulty in zip(wk.spotlight_subjects("2"), about):
            results.append(wk.score_about(difficulty, subject=subject, answer="a", guess="a"))
        both = ["easy"] * 3 + ["medium"] * 4 + ["hard"] * 3
        for difficulty in both:
            results.append(wk.score_predict(difficulty, answers={"1": "a", "2": "b"},
                                            predictions={"1": "b", "2": "a"}))
        for difficulty in both:
            results.append(wk.score_rank(difficulty, orders={"1": list("abcd"), "2": list("wxyz")},
                                         predictions={"1": list("wxyz"), "2": list("abcd")}))
        return results


class TotalsTests(SimpleTestCase):
    def test_race_totals_are_each_players_own_points(self):
        results = [wk.score_about("hard", subject="1", answer="a", guess="a"),
                   wk.score_predict("medium", answers={"1": "a", "2": "b"}, predictions={"1": "b", "2": "b"})]
        self.assertEqual(wk.totals(results), {"1": 2, "2": 3})

    def test_team_up_is_both_together(self):
        self.assertEqual(wk.team_score({"1": 2, "2": 3}), 5)

    def test_no_results_is_nothing(self):
        self.assertEqual(wk.totals([]), {"1": 0, "2": 0})

    def test_race_winner_or_tie(self):
        self.assertEqual(wk.race_winner({"1": 12, "2": 9}), "1")
        self.assertEqual(wk.race_winner({"1": 9, "2": 12}), "2")
        self.assertIsNone(wk.race_winner({"1": 9, "2": 9}))


class StarsTests(SimpleTestCase):
    def test_race_stars_are_against_one_players_most(self):
        self.assertEqual(wk.round_stars(8, ABOUT, style.RACE), 3)  # 8 of 10.
        self.assertEqual(wk.round_stars(5, ABOUT, style.RACE), 2)
        self.assertEqual(wk.round_stars(4, PREDICT, style.RACE), 1)  # 4 of 20.
        self.assertEqual(wk.round_stars(0, RANK, style.RACE), 0)

    def test_team_up_stars_are_against_both_together(self):
        self.assertEqual(wk.round_stars(16, ABOUT, style.TEAM), 3)  # 16 of 20.
        self.assertEqual(wk.round_stars(16, PREDICT, style.TEAM), 1)  # 16 of 40.
        self.assertEqual(wk.round_stars(32, RANK, style.TEAM), 3)

    def test_game_stars(self):
        self.assertEqual(wk.game_stars(48, style.RACE), 3)  # 48 of 60.
        self.assertEqual(wk.game_stars(40, style.RACE), 2)
        self.assertEqual(wk.game_stars(40, style.TEAM), 1)  # 40 of 120.
        self.assertEqual(wk.game_stars(60, style.TEAM), 2)


class SolvedTests(SimpleTestCase):
    def test_a_question_is_solved_when_at_least_one_guessed_right_counted_once(self):
        results = [
            wk.score_about("easy", subject="1", answer="a", guess="a"),  # Solved.
            wk.score_about("easy", subject="2", answer="a", guess="b"),  # Not.
            wk.score_predict("easy", answers={"1": "a", "2": "b"}, predictions={"1": "b", "2": "a"}),  # Both: once.
            wk.score_predict("easy", answers={"1": "a", "2": "b"}, predictions={"1": "c", "2": "c"}),  # Not.
            wk.score_rank("easy", orders={"1": list("abcd"), "2": list("wxyz")},
                          predictions={"1": list("wyxz"), "2": list("dcba")}),  # Top pick only: solved.
            wk.score_daily(subject="1", got_it=True),  # Solved.
        ]
        self.assertEqual(wk.solved_count(results), 4)

    def test_a_full_game_solves_at_most_thirty(self):
        self.assertEqual(wk.solved_count(MaximumTests.perfect_game()), 30)


class BadgesTests(SimpleTestCase):
    def test_the_names(self):
        self.assertEqual(wk.BADGE_NAMES, {wk.PERFECT_ROUND: "Perfect round", wk.SPOT_ON: "Spot on",
                                          wk.DEEP_CUT: "Deep cut"})

    def test_perfect_round_needs_full_points_on_every_question(self):
        game = MaximumTests.perfect_game()
        about = game[:10]
        self.assertIn(wk.PERFECT_ROUND, wk.badges_earned(about))
        missed = about[:-1] + [wk.score_about("hard", subject="1", answer="a", guess="b")]
        self.assertNotIn(wk.PERFECT_ROUND, wk.badges_earned(missed))

    def test_a_rank_it_top_pick_is_solved_but_not_perfect(self):
        # Owner, 2026-12-12: top pick only counts as solved; Perfect round needs the exact order.
        rank = MaximumTests.perfect_game()[20:]
        self.assertIn(wk.PERFECT_ROUND, wk.badges_earned(rank))
        top_only = wk.score_rank("hard", orders={"1": list("abcd"), "2": list("wxyz")},
                                 predictions={"1": list("wyxz"), "2": list("acbd")})
        self.assertEqual(wk.solved_count([top_only]), 1)
        self.assertNotIn(wk.PERFECT_ROUND, wk.badges_earned(rank[:-1] + [top_only]))

    def test_full_points_from_either_player_is_enough(self):
        # As with solved and every badge: either player, in either style.
        predict = MaximumTests.perfect_game()[10:20]
        one_each = [wk.score_predict(r["difficulty"], answers={"1": "a", "2": "b"},
                                     predictions={"1": "b", "2": "c"}) for r in predict]
        self.assertIn(wk.PERFECT_ROUND, wk.badges_earned(one_each))
        rank = MaximumTests.perfect_game()[20:]
        one_exact = wk.score_rank("hard", orders={"1": list("abcd"), "2": list("wxyz")},
                                  predictions={"1": list("wxyz"), "2": list("acbd")})  # 1 exact, 2 top pick.
        self.assertIn(wk.PERFECT_ROUND, wk.badges_earned(rank[:-1] + [one_exact]))

    def test_a_result_says_who_scored_full_points(self):
        top_only = wk.score_rank("hard", orders={"1": list("abcd"), "2": list("wxyz")},
                                 predictions={"1": list("wyxz"), "2": list("abcd")})
        self.assertEqual(top_only["full"], {"1": False, "2": True})
        self.assertEqual(wk.score_about("easy", subject="1", answer="a", guess="a")["full"], {"2": True})
        self.assertEqual(wk.score_daily(subject="2", got_it=False)["full"], {"1": False})
        self.assertEqual(wk.score_predict("easy", answers={"1": "a", "2": "b"},
                                          predictions={"1": "b", "2": "b"})["full"], {"1": True, "2": False})

    def test_no_results_earn_nothing(self):
        self.assertEqual(wk.badges_earned([]), set())

    def test_spot_on_is_a_rank_it_list_in_the_exact_order_by_either_player(self):
        exact = wk.score_rank("easy", orders={"1": list("abcd"), "2": list("wxyz")},
                              predictions={"1": list("wyxz"), "2": list("abcd")})
        self.assertIn(wk.SPOT_ON, wk.badges_earned([exact]))
        top = wk.score_rank("easy", orders={"1": list("abcd"), "2": list("wxyz")},
                            predictions={"1": list("wyxz"), "2": list("acbd")})
        self.assertNotIn(wk.SPOT_ON, wk.badges_earned([top]))

    def test_deep_cut_is_a_hard_predict_or_rank_it_question_both_got_right(self):
        both = {"answers": {"1": "a", "2": "b"}, "predictions": {"1": "b", "2": "a"}}
        self.assertIn(wk.DEEP_CUT, wk.badges_earned([wk.score_predict("hard", **both)]))
        self.assertNotIn(wk.DEEP_CUT, wk.badges_earned([wk.score_predict("medium", **both)]))
        one = wk.score_predict("hard", answers={"1": "a", "2": "b"}, predictions={"1": "b", "2": "c"})
        self.assertNotIn(wk.DEEP_CUT, wk.badges_earned([one]))
        rank = wk.score_rank("hard", orders={"1": list("abcd"), "2": list("wxyz")},
                             predictions={"1": list("wyxz"), "2": list("acbd")})  # Top picks, both.
        self.assertIn(wk.DEEP_CUT, wk.badges_earned([rank]))

    def test_spotlight_questions_never_earn_deep_cut(self):
        self.assertNotIn(wk.DEEP_CUT, wk.badges_earned([wk.score_about("hard", subject="1", answer="a",
                                                                         guess="a")]))


class TitlesTests(SimpleTestCase):
    def test_the_approved_titles_at_ten_fifty_and_two_hundred(self):
        self.assertEqual(wk.TITLES, ("Getting Warmer", "Mind Readers", "Know You By Heart"))
        self.assertEqual([wk.title(n) for n in (9, 10, 49, 50, 199, 200, 1000)],
                         [None, "Getting Warmer", "Getting Warmer", "Mind Readers", "Mind Readers",
                          "Know You By Heart", "Know You By Heart"])
