"""Scoreboard checkpoint 2: what a space keeps per Race / Team up game
(play.models.StyleRecord) and how a finished round and game add to it.

- Puzzles solved: every finished round adds its solved puzzles, in both
  styles. Only ever goes up.
- Badges: earned once, with the date, never twice; the round that earns one
  says so (for its end screen), and so does the round that reaches a title.
- Best round: Team up only, as before.
- Race head-to-head: a finished game (all 3 rounds) adds a win to the
  player who scored more, or a tie. Unfinished games add nothing.
- Nothing is sent to anyone about any of it.
- The download has it, with the head-to-head from your side."""

import json
from unittest import mock

from accounts.export import export_for
from game.models import EmojiPuzzle
from notifications.models import Notification
from play.games import play_style as ps
from play.models import StyleRecord

from .test_style_record import RecordSetup


@mock.patch("play.modes.notify")
class RecordingTests(RecordSetup):
    def record(self):
        return StyleRecord.objects.get(space=self.couple, game="emoji_decoder")

    def last_round(self, room):
        room.refresh_from_db()
        return room.state["round_scores"][-1]

    def play_game(self, style_name, solve_by_round):
        room = self.room(style_name)
        for number, solve in enumerate(solve_by_round, 1):
            if number > 1:
                room = self.act(self.ann, room, "next_round")
            room = self.play_round(room, solve=solve)
        return room

    def test_new_fields_start_empty(self, _):
        record = StyleRecord.objects.create(space=self.couple, game="emoji_decoder")
        record.refresh_from_db()
        self.assertEqual((record.best_round, record.achieved_at, record.solved, record.race_wins_1,
                          record.race_wins_2, record.race_ties, record.badge_list()), (0, None, 0, 0, 0, 0, []))

    def test_puzzles_solved_add_up_in_both_styles(self, _):
        room = self.play_round(self.room("team"), solve={0, 1})
        self.assertEqual(self.record().solved, 2)
        room = self.act(self.ann, room, "next_round")
        self.play_round(room, solve={0})
        self.assertEqual(self.record().solved, 3)
        room = self.act(self.ann, room, "reset")
        room = self.act(self.ben, room, "style", style="race")
        room = self.act(self.ann, room, "start")
        self.play_round(room, solve={0, 2})
        self.assertEqual(self.record().solved, 5)

    def test_a_badge_is_kept_once_with_its_date_and_the_round_says_so(self, _):
        room = self.play_round(self.room("team"), solve={9})  # Round 1's final: hard, no hint.
        self.assertEqual(sorted(self.last_round(room)["new_badges"]), [ps.DOUBLE_FINAL, ps.HARD_NO_HINT])
        badges = self.record().badge_list()
        self.assertEqual(sorted(b["key"] for b in badges), [ps.DOUBLE_FINAL, ps.HARD_NO_HINT])
        self.assertTrue(all(b["earned_at"] for b in badges))
        room = self.act(self.ann, room, "next_round")
        room = self.play_round(room, solve={len(room.state["puzzles"]) - 1})
        self.assertNotIn("new_badges", self.last_round(room))  # Already earned.
        self.assertEqual(len(self.record().badge_list()), 2)

    def test_a_perfect_round(self, _):
        room = self.room("team")
        room = self.play_round(room, solve=set(range(len(room.state["puzzles"]))))
        self.assertIn(ps.PERFECT_ROUND, self.last_round(room)["new_badges"])

    def test_the_round_that_reaches_a_title_says_so(self, _):
        room = self.room("team")
        room = self.play_round(room, solve=set(range(len(room.state["puzzles"]))))  # 10 solved.
        self.assertEqual(self.last_round(room)["new_title"], "Emoji Rookies")
        room = self.act(self.ann, room, "next_round")
        room = self.play_round(room, solve={0})
        self.assertNotIn("new_title", self.last_round(room))

    def test_race_adds_a_win_only_for_a_finished_game(self, _):
        room = self.play_game("race", [{0}, {0}])  # Two rounds: unfinished.
        record = self.record()
        self.assertEqual((record.race_wins_1, record.race_wins_2, record.race_ties), (0, 0, 0))
        room = self.act(self.ann, room, "next_round")
        self.play_round(room, solve={0})  # Ann (slot 1) solves: she wins the game.
        record = self.record()
        self.assertEqual((record.race_wins_1, record.race_wins_2, record.race_ties), (1, 0, 0))

    def test_a_tied_game(self, _):
        self.play_game("race", [set(), set(), set()])
        record = self.record()
        self.assertEqual((record.race_wins_1, record.race_wins_2, record.race_ties), (0, 0, 1))

    def test_team_up_never_touches_the_head_to_head(self, _):
        self.play_game("team", [{0}, {0}, {0}])
        record = self.record()
        self.assertEqual((record.race_wins_1, record.race_wins_2, record.race_ties), (0, 0, 0))

    def test_nothing_is_sent_to_anyone(self, page_event):
        with mock.patch("notifications.push.send_text") as push:
            room = self.room("team")
            self.play_round(room, solve=set(range(len(room.state["puzzles"]))))
        push.assert_not_called()
        self.assertFalse(Notification.objects.exists())
        self.assertFalse([c for c in page_event.call_args_list if "badge" in json.dumps(c.args, default=str)])

    def test_the_download_has_it_with_the_head_to_head_from_your_side(self, _):
        self.play_game("race", [{0}, {0}, {0}])
        for user, mine, theirs in ((self.ann, 1, 0), (self.ben, 0, 1)):
            data = json.loads(json.dumps(export_for(user), default=str))
            space = next(s for s in data["spaces"] if s["kind"] == "couple")
            board = next(r for r in space["game_rooms"] if r["game"] == "emoji_decoder")["scoreboard"]
            self.assertEqual(board["race_record"], {"you": mine, "the_other_person": theirs, "ties": 0})
            self.assertEqual(board["puzzles_solved"], 3)
            self.assertEqual(board["best_round"], None)


@mock.patch("play.modes.notify")
class ShelfTests(RecordSetup):
    """The trophy shelf on the game's start screen: the page's snapshot
    carries it, for this space only, the head-to-head from each side."""

    def shelf(self, user):
        from play import services
        from play.models import GameRoom

        return services.snapshot(GameRoom.objects.get(couple=self.couple, game="emoji_decoder"), user)["shelf"]

    def test_empty_before_anything(self, _):
        self.room("team")
        self.assertEqual(self.shelf(self.ann), {"title": None, "solved": 0, "next": 10,
                                                "next_title": "Emoji Rookies", "best": None, "best_bet": None,
                                                "badges": [], "race": None})

    def test_filled_in(self, _):
        StyleRecord.objects.create(space=self.couple, game="emoji_decoder", best_round=24, solved=63,
                                   race_wins_1=5, race_wins_2=3, race_ties=1,
                                   badges=[{"key": ps.PERFECT_ROUND, "earned_at": "2026-12-03T10:00:00+00:00"}])
        self.room("team")
        self.assertEqual(self.shelf(self.ann), {"title": "Code Crackers", "solved": 63, "next": 200,
                                                "next_title": "Decoder Legends", "best": 24, "best_bet": None,
                                                "badges": ["Perfect round"],
                                                "race": {"you": 5, "partner": 3, "ties": 1}})
        self.assertEqual(self.shelf(self.ben)["race"], {"you": 3, "partner": 5, "ties": 1})

    def test_no_next_title_after_the_top_one(self, _):
        StyleRecord.objects.create(space=self.couple, game="emoji_decoder", solved=250)
        self.room("team")
        shelf = self.shelf(self.ann)
        self.assertEqual((shelf["title"], shelf["next"], shelf["next_title"]), ("Decoder Legends", None, None))

    def test_only_this_spaces(self, _):
        from chat.tests import make_couple

        other, _users = make_couple("cy@example.com", "dee@example.com")
        StyleRecord.objects.create(space=other, game="emoji_decoder", best_round=99, solved=500)
        self.room("team")
        self.assertEqual((self.shelf(self.ann)["best"], self.shelf(self.ann)["solved"]), (None, 0))
