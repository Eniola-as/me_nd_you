"""Scoreboard checkpoint 1 (plan me_nd_you_review/SCOREBOARD_PLAN.md; owner's
decisions, 3 Dec 2026): the shared Race / Team up rules, as pure functions,
and what each puzzle's result keeps so they can be applied.

- Stars: any points ★, 50% of the maximum ★★, 80% ★★★; no points, none.
- Titles at 10 / 50 / 200 puzzles solved; each game names them (Emoji
  Decoder: Emoji Rookies, Code Crackers, Decoder Legends).
- "Puzzles solved" counts puzzles solved in both styles.
- Badges, earned in either style: a perfect round (every puzzle solved), a
  puzzle of the hardest kind solved without the hint, the double final
  solved.
- Nothing here ever goes down; nothing is stored yet (checkpoint 2)."""

from django.test import SimpleTestCase

from game import emoji
from play.games import play_style as ps
from play.games.emoji_decoder import EmojiDecoderGame

from .test_emoji_decoder import Play


def result(solved_by=(), hinted=(), kind="easy", final=False):
    """One puzzle's result as the game keeps it."""
    return {"places": {slot: (1 + i if slot in solved_by else None) for i, slot in enumerate(("1", "2"))},
            "hinted": {slot: slot in hinted for slot in ("1", "2")}, "kind": kind, "final": final}


class StarTests(SimpleTestCase):
    def test_thresholds(self):
        for score, stars in ((0, 0), (1, 1), (19, 1), (20, 2), (31, 2), (32, 3), (40, 3), (55, 3)):
            with self.subTest(score=score):
                self.assertEqual(ps.stars(score, 40), stars)

    def test_nothing_possible_means_no_stars(self):
        self.assertEqual(ps.stars(0, 0), 0)
        self.assertEqual(ps.stars(5, 0), 0)


class TitleTests(SimpleTestCase):
    NAMES = ("Emoji Rookies", "Code Crackers", "Decoder Legends")

    def test_milestones(self):
        for solved, title in ((0, None), (9, None), (10, "Emoji Rookies"), (49, "Emoji Rookies"),
                              (50, "Code Crackers"), (199, "Code Crackers"), (200, "Decoder Legends"),
                              (5000, "Decoder Legends")):
            with self.subTest(solved=solved):
                self.assertEqual(ps.title_for(solved, self.NAMES), title)

    def test_the_next_milestone(self):
        for solved, upcoming in ((0, 10), (10, 50), (63, 200), (200, None)):
            self.assertEqual(ps.next_milestone(solved), upcoming)

    def test_emoji_decoder_names_its_titles_and_its_hardest_kind(self):
        game = EmojiDecoderGame()
        self.assertEqual(game.titles, self.NAMES)
        self.assertEqual(game.hardest_kind, emoji.HARD)


class SolvedTests(SimpleTestCase):
    def test_a_puzzle_counts_once_whoever_solved_it(self):
        results = [result(("1",)), result(("1", "2")), result(), result(("2",))]
        self.assertEqual(ps.solved_count(results), 3)


class BadgeTests(SimpleTestCase):
    def test_perfect_round(self):
        whole = [result(("1",)), result(("2",)), result(("1", "2"), final=True)]
        self.assertIn(ps.PERFECT_ROUND, ps.badges_earned(whole, "hard"))
        self.assertNotIn(ps.PERFECT_ROUND, ps.badges_earned([*whole[:2], result(final=True)], "hard"))
        self.assertEqual(ps.badges_earned([], "hard"), set())

    def test_hardest_kind_without_the_hint(self):
        self.assertIn(ps.HARD_NO_HINT, ps.badges_earned([result(("1",), kind="hard")], "hard"))
        self.assertNotIn(ps.HARD_NO_HINT, ps.badges_earned([result(("1",), hinted=("1",), kind="hard")], "hard"))
        self.assertNotIn(ps.HARD_NO_HINT, ps.badges_earned([result(("1",), kind="medium")], "hard"))
        # Race: one of you solved it without the hint, the other with it.
        self.assertIn(ps.HARD_NO_HINT, ps.badges_earned([result(("1", "2"), hinted=("1",), kind="hard")], "hard"))

    def test_the_double_final(self):
        self.assertIn(ps.DOUBLE_FINAL, ps.badges_earned([result(), result(("2",), final=True)], "hard"))
        self.assertNotIn(ps.DOUBLE_FINAL, ps.badges_earned([result(("1",)), result(final=True)], "hard"))

    def test_results_from_before_the_scoreboard_award_only_what_they_prove(self):
        """A game in progress at the deploy keeps results without the new
        fields: no crash, and only the perfect round can be told."""
        old = [{"places": {"1": 1, "2": None}}, {"places": {"1": None, "2": 1}}]
        self.assertEqual(ps.badges_earned(old, "hard"), {ps.PERFECT_ROUND})
        self.assertEqual(ps.solved_count(old), 2)

    def test_every_badge_has_a_name(self):
        self.assertEqual(set(ps.BADGE_NAMES), {ps.PERFECT_ROUND, ps.HARD_NO_HINT, ps.DOUBLE_FINAL})


class ResultFieldTests(SimpleTestCase):
    """Each puzzle's result keeps its kind, whether it was the double final and
    who used the hint (in the room's state only; never shown as such)."""

    def test_team_up_shares_the_hint(self):
        play = Play(style="team")
        play.do(1, "hint")
        play.solve(2)
        last = play.state["results"][-1]
        self.assertEqual(last["hinted"], {"1": True, "2": True})
        self.assertFalse(last["final"])  # The first puzzle of the round.

    def test_race_keeps_each_players_hint(self):
        play = Play(style="race")
        play.do(1, "hint")
        play.solve(2)
        play.solve(1)
        self.assertEqual(play.state["results"][-1]["hinted"], {"1": True, "2": False})

    def test_the_last_puzzle_of_a_round_is_marked_final(self):
        play = Play(style="team")
        play.finish_round()
        finals = [r["final"] for r in play.state["results"]]
        self.assertEqual(finals, [False] * (len(finals) - 1) + [True])

    def test_kinds_match_the_puzzles(self):
        play = Play(style="team")
        kinds = [play.state["kinds"][key] for key in play.state["puzzles"]]
        play.finish_round()
        self.assertEqual([r["kind"] for r in play.state["results"]], kinds)

    def test_the_views_dont_add_them(self):
        play = Play(style="race")
        play.do(1, "hint")
        play.finish_round()
        for slot in (1, 2):
            for shown in play.view(slot)["results"]:
                self.assertNotIn("hinted", shown)


class EndScreenDataTests(SimpleTestCase):
    """Checkpoint 3: what a round's and a game's end screen get from the
    server (the stars are worked out here, once, with play_style.stars)."""

    def test_a_round_end_has_its_stars(self):
        play = Play(style="team")
        play.solve(1)  # Easy, first: 2 of round 1's 30.
        play.do(1, "next")
        play.do(2, "next")
        play.finish_round()
        view = play.view(1)
        self.assertEqual(view["stars"], {"round": ps.stars(2, 30), "game": None})

    def test_each_round_keeps_what_it_could_have_been_worth(self):
        play = Play(style="race")
        play.finish_round()
        self.assertEqual(play.state["round_scores"][-1]["possible"], 30)

    def test_the_game_end_has_the_games_stars_too(self):
        play = Play(style="race")
        for number in (1, 2, 3):
            if number > 1:
                play.do(1, "next_round")
            if play.state["phase"] == "betting":  # Round 3: the look runs out, no bets.
                play.settle(play.state["look_until"] - play.now)
            play.solve(1)
            play.do(2, "give_up")  # Race: Ben is still in.
            play.do(1, "next")
            play.do(2, "next")
            play.finish_round()
        possible = sum(r["possible"] for r in play.state["round_scores"])
        for slot in (1, 2):
            view = play.view(slot)
            self.assertTrue(view["game_over"])
            self.assertEqual(view["stars"]["game"], ps.stars(view["totals"]["mine"], possible))
        self.assertEqual(play.view(2)["stars"], {"round": 0, "game": 0})  # Ben solved nothing.

    def test_the_round_says_whats_new_by_name(self):
        play = Play(style="team")
        play.finish_round()
        play.state["round_scores"][-1].update(new_badges=[ps.PERFECT_ROUND, ps.DOUBLE_FINAL],
                                              new_title="Emoji Rookies")  # As the service marks it.
        for slot in (1, 2):
            self.assertEqual(play.view(slot)["news"],
                             {"badges": ["Perfect round", "Double final"], "title": "Emoji Rookies"})

    def test_nothing_new_and_no_stars_while_playing(self):
        play = Play(style="team")
        self.assertIsNone(play.view(1)["stars"])
        self.assertIsNone(play.view(1)["news"])
        play.finish_round()
        self.assertIsNone(play.view(1)["news"])
