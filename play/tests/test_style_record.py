"""The team's best round per space (owner, 2026-11-28): Team up only, one
record per space and game, a celebration when a round beats it, and the
numbers the page needs to tell whether this round is on pace. Like
everything in a space, it stays while a closed space can still be
reopened and goes with the space in the purge (accounts.deletion)."""

import json
import uuid
from datetime import timedelta
from unittest import mock

from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from accounts import deletion
from accounts.export import export_for
from chat.tests import make_couple
from couples import services as couples
from couples.models import CLOSED_SPACE_RETENTION
from game.models import EmojiPuzzle
from play import modes, services
from play.games import play_style as style
from play.models import GameRoom, StyleRecord

T0 = 1_000_000_000


class NewBestTests(SimpleTestCase):
    def test_a_new_best_beats_the_old_one_and_zero_never_counts(self):
        self.assertTrue(style.is_new_best(5, None))
        self.assertTrue(style.is_new_best(6, 5))
        self.assertFalse(style.is_new_best(5, 5))  # Equal isn't new.
        self.assertFalse(style.is_new_best(4, 5))
        self.assertFalse(style.is_new_best(0, None))  # A round with nothing isn't a best.


class RecordSetup(TestCase):
    """A couple space with Emoji Decoder, both present, and helpers to play it."""

    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.clock = mock.patch("play.services.now_ms", return_value=T0)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        from play.tests.test_emoji_decoder import both_present

        both_present(self, self.couple, self.ann, self.ben)

    def room(self, style_name="team"):
        modes.start(self.ann, self.couple, "emoji")
        room = services.room_for(self.ann, self.couple, "emoji_decoder", "emoji")
        if style_name != "race":
            room = self.act(self.ben, room, "style", style=style_name)
        return self.act(self.ann, room, "start")

    def act(self, user, room, action, **payload):
        room.refresh_from_db()
        if action in ("guess", "hint", "give_up", "bet"):
            payload["card"] = room.state["current"]["key"]
        services.apply_action(user, room.pk, action, room.version, str(uuid.uuid4()), payload or None)
        room.refresh_from_db()
        return room

    def play_round(self, room, solve=(), hearts=None):
        """Solve the puzzles at the given positions (Ann), give up on the rest.
        In the bet round, both bet first: `hearts` by position, else 0."""
        hearts = hearts or {}
        for position in range(len(room.state["puzzles"])):
            for user in (self.ann, self.ben):
                if room.state["phase"] == "betting":
                    room = self.act(user, room, "bet", hearts=hearts.get(position, 0))
            if position in solve:
                answer = EmojiPuzzle.objects.get(pk=room.state["current"]["key"][2:]).answer
                room = self.act(self.ann, room, "guess", text=answer)
                if room.state["phase"] == "guessing":  # Race: Ben is still in.
                    room = self.act(self.ben, room, "give_up")
            else:
                for user in (self.ann, self.ben):
                    if room.state["phase"] == "guessing":
                        room = self.act(user, room, "give_up")
            for user in (self.ann, self.ben):
                if room.state["phase"] == "reveal":
                    room = self.act(user, room, "next")
        return room

    def state(self, room, user=None):
        return services.snapshot(GameRoom.objects.get(pk=room.pk), user or self.ann)


@mock.patch("play.modes.notify")
class RecordTests(RecordSetup):
    def test_the_first_team_round_with_points_is_the_best_and_is_celebrated(self, _):
        room = self.play_round(self.room(), solve={0, 1})  # Two easy ones: 4 points.
        snap = self.state(room)
        self.assertEqual((snap["state"]["phase"], snap["state"]["team_score"]), ("round_over", 4))
        self.assertEqual((snap["state"]["new_best"], snap["best_round"]), (True, 4))
        record = StyleRecord.objects.get(space=self.couple, game="emoji_decoder")
        self.assertEqual(record.best_round, 4)
        self.assertEqual(self.state(room, self.ben)["state"]["new_best"], True)  # Both see it.

    def test_a_lower_or_equal_round_keeps_the_best(self, _):
        room = self.play_round(self.room(), solve={0, 1})
        room = self.act(self.ben, room, "next_round")
        room = self.play_round(room, solve={0})  # One medium: 3 points.
        snap = self.state(room)
        self.assertEqual((snap["state"]["team_score"], snap["state"]["new_best"], snap["best_round"]), (3, False, 4))
        self.assertEqual(StyleRecord.objects.get().best_round, 4)

    def test_a_better_round_beats_it(self, _):
        room = self.play_round(self.room(), solve={0})
        room = self.act(self.ann, room, "next_round")
        room = self.play_round(room, solve={0, 1})  # 6 > 2.
        self.assertEqual(self.state(room)["state"]["new_best"], True)
        self.assertEqual(StyleRecord.objects.get().best_round, 6)

    def test_a_round_ended_by_the_clock_counts_too(self, _):
        room = self.play_round(self.room(), solve={0})
        room.refresh_from_db()
        # Replay the round's last reveal running out on its own.
        room = self.act(self.ann, room, "reset")
        room = self.act(self.ann, room, "start")
        StyleRecord.objects.all().delete()
        for position in range(9):
            if position == 0:
                room = self.act(self.ann, room, "guess",
                                text=EmojiPuzzle.objects.get(pk=room.state["current"]["key"][2:]).answer)
            else:
                room = self.act(self.ann, room, "give_up")
                room = self.act(self.ben, room, "give_up")
            room = self.act(self.ann, room, "next")
            room = self.act(self.ben, room, "next")
        room = self.act(self.ann, room, "give_up")
        room = self.act(self.ben, room, "give_up")
        self.now.return_value = T0 + 3_000  # The last reveal ends on the page's nudge.
        snap = self.state(room)
        self.assertEqual((snap["state"]["phase"], snap["state"]["new_best"], snap["best_round"]),
                         ("round_over", True, 2))

    def test_race_and_empty_rounds_never_set_a_best_round(self, _):
        # The scoreboard (3 Dec 2026) keeps a record for Race too (puzzles
        # solved, the head-to-head), but only Team up sets a best round.
        room = self.play_round(self.room("race"), solve={0})
        self.assertEqual(StyleRecord.objects.get().best_round, 0)
        self.assertIsNone(self.state(room)["best_round"])
        room = self.act(self.ann, room, "reset")
        room = self.act(self.ben, room, "style", style="team")
        room = self.act(self.ann, room, "start")
        self.play_round(room)
        self.assertEqual(StyleRecord.objects.get().best_round, 0)
        self.assertIsNone(self.state(room)["best_round"])

    def test_one_record_per_space_and_game(self, _):
        StyleRecord.objects.create(space=self.couple, game="emoji_decoder", best_round=3, achieved_at=timezone.now())
        with self.assertRaises(IntegrityError), transaction.atomic():
            StyleRecord.objects.create(space=self.couple, game="emoji_decoder", best_round=4,
                                       achieved_at=timezone.now())
        StyleRecord.objects.create(space=self.couple, game="another_game", best_round=1, achieved_at=timezone.now())
        other, _ = make_couple("cy@example.com", "dee@example.com")
        StyleRecord.objects.create(space=other, game="emoji_decoder", best_round=9, achieved_at=timezone.now())
        self.assertEqual(StyleRecord.objects.count(), 3)

    def test_each_space_has_its_own_best(self, _):
        StyleRecord.objects.create(space=self.couple, game="emoji_decoder", best_round=7, achieved_at=timezone.now())
        other, (cy, _dee) = make_couple("cy@example.com", "dee@example.com")
        modes.start(cy, other, "emoji")
        room = services.room_for(cy, other, "emoji_decoder", "emoji")
        self.assertIsNone(services.snapshot(room, cy)["best_round"])
        self.assertEqual(self.state(self.room())["best_round"], 7)

    def test_it_stays_while_a_closed_space_can_reopen_and_goes_in_the_purge(self, _):
        self.play_round(self.room(), solve={0})
        couples.close_couple(self.ann, self.couple)
        self.assertTrue(StyleRecord.objects.filter(space=self.couple).exists())  # Like its rooms and chat.
        deletion.purge_due(now=timezone.now() + CLOSED_SPACE_RETENTION + timedelta(seconds=1))
        self.assertFalse(StyleRecord.objects.exists())

    def test_deleting_an_account_closes_its_spaces_and_the_purge_takes_the_record(self, _):
        self.play_round(self.room(), solve={0})
        deletion.request_deletion(self.ben)
        self.assertTrue(StyleRecord.objects.exists())  # Ben can still cancel within 7 days.
        deletion.purge_due(now=timezone.now() + max(CLOSED_SPACE_RETENTION, deletion.DELETION_GRACE)
                           + timedelta(seconds=1))
        self.assertFalse(StyleRecord.objects.exists())

    def test_download_my_data_includes_it_with_the_games_progress(self, _):
        # Inside "your game progress as you see it": the description needs no new words.
        self.play_round(self.room(), solve={0})
        data = json.loads(json.dumps(export_for(self.ann), default=str))
        space = next(s for s in data["spaces"] if s["kind"] == "couple")
        room = next(r for r in space["game_rooms"] if r["game"] == "emoji_decoder")
        self.assertEqual(room["scoreboard"]["best_round"], 2)
        self.assertNotIn("best_rounds", space)


class OnPaceDataTests(SimpleTestCase):
    """What the page needs to tell whether a Team up round is on pace:
    the points possible so far and in the whole round (each item at its
    full value, the final one doubled)."""

    def test_round_one(self):
        from play.tests.test_emoji_decoder import Play

        play = Play(style="team")
        view = play.view(1)
        # 5 easy (2), 4 medium (3), the hard final doubled (8): 10 + 12 + 8.
        self.assertEqual((view["possible_so_far"], view["round_possible"]), (0, 30))
        play.end_puzzle()
        play.end_puzzle()
        self.assertEqual(play.view(2)["possible_so_far"], 4)
        for _ in range(8):
            play.end_puzzle()
        self.assertEqual(play.view(1)["possible_so_far"], 30)


@mock.patch("play.modes.notify")
class BestBetRoundTests(RecordSetup):
    """Round 3 is the bet round (owner, 2026-12-13): its hearts can take it
    past any other round, so its best is kept on its own and bet rounds are
    only compared with bet rounds."""

    def to_round_three(self):
        room = self.play_round(self.room(), solve={0, 1})  # 4: the best round.
        room = self.act(self.ben, room, "next_round")
        room = self.play_round(room, solve={0})
        return self.act(self.ann, room, "next_round")

    def test_a_bet_round_sets_its_own_best_and_leaves_the_other(self, _):
        room = self.to_round_three()
        self.assertEqual(room.state["phase"], "betting")
        room = self.play_round(room, solve={0}, hearts={0: 2})  # 3 points + 2 hearts; then no bets.
        record = StyleRecord.objects.get()
        self.assertEqual((record.best_round, record.best_bet_round), (4, 5))
        snap = self.state(room)
        self.assertEqual((snap["state"]["new_best"], snap["best_round"], snap["best_bet_round"]), (True, 4, 5))
        self.assertEqual(snap["shelf"]["best_bet"], 5)

    def test_a_non_bet_round_never_counts_against_the_bet_best(self, _):
        StyleRecord.objects.create(space=self.couple, game="emoji_decoder", best_round=30, best_bet_round=1)
        room = self.play_round(self.to_round_three(), solve={0})
        self.assertEqual(self.state(room)["state"]["new_best"], True)  # 3 > 1, though 3 < 30.
        record = StyleRecord.objects.get()
        self.assertEqual((record.best_round, record.best_bet_round), (30, 3))

    def test_bets_never_reach_the_rooms_history(self, _):
        from play.models import RoomEvent

        room = self.to_round_three()
        self.act(self.ann, room, "bet", hearts=3)
        event = RoomEvent.objects.filter(room=room, kind="bet").get()
        self.assertEqual(event.payload, {})
