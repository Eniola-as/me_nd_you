"""Who Knows Who Best, CP5: the scoreboard (docs/WHO_KNOWS_PLAN.md §4).

A finished round adds to the space's StyleRecord for this game, once,
under a row lock, as Emoji Decoder's does: questions solved in both
styles, the three badges (each earned once and kept with its first date),
the titles at 10, 50 and 200, Team up's best round, and a finished Race
game's win or tie. It's this game's own row: Emoji Decoder's is never
touched. Nobody is told; it's in "Download my data"."""

import json
import threading
import uuid
from unittest import mock, skipUnless

from django.db import connection
from django.test import TestCase, TransactionTestCase

from accounts.export import export_for
from chat.tests import make_couple
from play import services
from play.games import play_style as ps
from play.games import who_knows_scoring as wk
from play.models import StyleRecord

from . import test_who_knows_play as play_tests
from .test_who_knows_play import make_bank


class Helpers:
    """The play tests' way of playing, shared (the module, not the class,
    is imported, so its tests aren't run twice)."""

    room = play_tests.PlayTests.room
    act = play_tests.PlayTests.act
    answer = play_tests.PlayTests.answer
    play_round = play_tests.PlayTests.play_round
    record = play_tests.PlayTests.record

    def make_space(self):
        make_bank()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.slot = {self.couple.memberships.get(user=user).slot: user for user in (self.ann, self.ben)}

    def play_game(self, room, right=True):
        """Three rounds; returns the room at the third round's end."""
        for number in range(ps.ROUNDS_PER_GAME):
            if number:
                room = self.act(self.ben, room, "next_round")
            room = self.play_round(room, right)
        return room

    def keys(self):
        return [badge["key"] for badge in self.record().badge_list()]


@mock.patch("play.modes.notify")
class ScoreboardTests(Helpers, TestCase):
    def setUp(self):
        self.make_space()

    def test_a_perfect_game_earns_each_badge_once_in_the_round_that_earns_it(self, _):
        room = self.play_game(self.room())
        self.assertEqual(self.record().solved, 30)  # Every question solved, in all three rounds.
        self.assertEqual(sorted(self.keys()), sorted([wk.PERFECT_ROUND, wk.DEEP_CUT, wk.SPOT_ON]))
        news = [scores.get("new_badges") for scores in room.state["round_scores"]]
        # About me: Perfect round. Rank It: Deep cut (both exact on a hard one)
        # and Spot on (Perfect round again, already kept). Predict: nothing new.
        self.assertEqual(news, [[wk.PERFECT_ROUND], sorted([wk.DEEP_CUT, wk.SPOT_ON]), None])

    def test_a_badge_keeps_its_first_date(self, _):
        room = self.play_game(self.room())
        dates = {badge["key"]: badge["earned_at"] for badge in self.record().badge_list()}
        room = self.act(self.ann, room, "new_game")  # Straight into its first round.
        room = self.play_round(room)
        self.assertEqual({badge["key"]: badge["earned_at"] for badge in self.record().badge_list()}, dates)
        self.assertNotIn("new_badges", room.state["round_scores"][-1])

    def test_the_rounds_that_reach_the_next_titles_say_so(self, _):
        StyleRecord.objects.create(space=self.couple, game="who_knows", solved=45)
        room = self.play_round(self.room())
        self.assertEqual(room.state["round_scores"][-1]["new_title"], "Mind Readers")
        StyleRecord.objects.filter(space=self.couple, game="who_knows").update(solved=195)
        room = self.act(self.ben, room, "next_round")
        room = self.play_round(room)
        self.assertEqual(room.state["round_scores"][-1]["new_title"], "Know You By Heart")
        self.assertEqual(self.record().solved, 205)

    def test_solved_counts_in_race_too_but_a_win_only_when_the_game_is_over(self, _):
        room = self.play_round(self.room(ps.RACE))
        record = self.record()
        self.assertEqual((record.solved, record.best_round), (10, 0))  # No best round in Race.
        self.assertEqual((record.race_wins_1, record.race_wins_2, record.race_ties), (0, 0, 0))
        self.assertEqual(room.state["phase"], "round_over")

    def test_team_up_never_touches_the_head_to_head(self, _):
        self.play_game(self.room())
        record = self.record()
        self.assertEqual((record.race_wins_1, record.race_wins_2, record.race_ties), (0, 0, 0))

    def test_its_record_is_its_own_and_emoji_decoders_is_untouched(self, _):
        badges = [{"key": "fast_fingers", "earned_at": "2026-12-01T00:00:00+00:00"}]
        StyleRecord.objects.create(space=self.couple, game="emoji_decoder", solved=7, best_round=12, badges=badges)
        self.play_round(self.room())
        emoji = StyleRecord.objects.get(space=self.couple, game="emoji_decoder")
        self.assertEqual((emoji.solved, emoji.best_round, emoji.badge_list()), (7, 12, badges))
        self.assertEqual(StyleRecord.objects.filter(space=self.couple).count(), 2)

    def test_another_space_keeps_its_own(self, _):
        other, (cara, dan) = make_couple("cara@example.com", "dan@example.com")
        self.play_round(self.room())
        self.assertFalse(StyleRecord.objects.filter(space=other).exists())

    def test_both_players_download_it_with_their_game_progress(self, _):
        self.play_round(self.room())
        for user in (self.ann, self.ben):
            data = json.loads(json.dumps(export_for(user), default=str))
            space = next(s for s in data["spaces"] if s["kind"] == "couple")
            room = next(r for r in space["game_rooms"] if r["game"] == "who_knows")
            # The download's key is the scoreboard's existing one, shared with Emoji Decoder.
            self.assertEqual((room["scoreboard"]["puzzles_solved"], room["scoreboard"]["best_round"]), (10, 20))
            self.assertEqual([b["badge"] for b in room["scoreboard"]["badges"]], [wk.PERFECT_ROUND])


@skipUnless(connection.vendor == "postgresql", "Real concurrency needs PostgreSQL.")
class SimultaneousTests(Helpers, TransactionTestCase):
    """Both press Next on a round's last reveal at the same moment: the
    round ends once, and the scoreboard adds it once."""

    serialized_rollback = True

    def test_the_round_is_added_once(self):
        self.make_space()
        with mock.patch("play.modes.notify"):
            room = self.room()
            while True:
                room = self.answer(room)
                if room.state["index"] == len(room.state["questions"]) - 1:  # The round's last question.
                    break
                room = self.act(self.ann, room, "next")
        self.assertEqual(room.state["phase"], "reveal")
        version, results = room.version, []
        barrier = threading.Barrier(2)

        def press(user):
            try:
                barrier.wait()
                services.apply_action(user, room.pk, "next", version, str(uuid.uuid4()))
                results.append("ok")
            except services.PlayError as error:
                results.append(type(error).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=press, args=(user,)) for user in (self.ann, self.ben)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        room.refresh_from_db()
        self.assertEqual(sorted(results), ["Stale", "ok"])
        self.assertEqual(room.state["phase"], "round_over")
        self.assertEqual(self.record().solved, 10)
