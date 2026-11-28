"""Changing the comfort level mid-game (owner, 2026-11-26). Open games follow
at once, for both partners, under the engine's locks, and both are told
after the change commits:
- lower: cards above the new level leave decks, pools and piles; one on
  screen is replaced straight away (its answers or picks go with it), and a
  previous card's text above the level is forgotten;
- higher: newly allowed cards are mixed into the unplayed part;
- Spicy Only below Spicy switches the couple to Questions, keeping Spicy
  Only's progress for later, and a pending request for it is cancelled.
Partners only learn the level they play at, never whose setting it is."""

import importlib
import json
import threading
import uuid
from unittest import mock, skipUnless

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings

import me_nd_you.asgi
from couples.models import Membership
from game.levels import SPICY, SWEET
from game.models import CustomQuestion, Question
from notifications import services as notifications
from notifications.models import Notification
from play import comfort, modes, services
from play.models import CoupleMode, GameRoom, RoomEvent

from .test_comfort_enforcement import LEAK, Player, make_couple, marked_bank, set_comfort

GAME_MODES = ["questions", "would", "truth", "challenge", "mixed"]


class ChangeSetup(TestCase):
    def setUp(self):
        self.couple, self.users = make_couple("ann@example.com", "ben@example.com")
        self.ann, self.ben = self.users
        marked_bank(self.couple)
        set_comfort(self.couple, SPICY, SPICY)
        patcher = mock.patch("play.modes.notify")
        self.mode_notify = patcher.start()
        self.addCleanup(patcher.stop)

    def start(self, mode):
        with self.captureOnCommitCallbacks(execute=True):
            modes.start(self.ann, self.couple, mode)

    def change(self, user, level):
        with mock.patch("play.services.notify_room") as notify_room, \
                self.captureOnCommitCallbacks(execute=True) as callbacks:
            result = comfort.set_level(user, self.couple, level)
        self.callbacks = callbacks
        return result, notify_room

    @staticmethod
    def current_text(player):
        player.room.refresh_from_db()
        return (player.room.state.get("current") or {}).get("text", "")

    def until_spicy_on_screen(self, player):
        """Plays on until a card above Sweet is on screen."""
        state = player.look()
        for _ in range(40):
            if LEAK in self.current_text(player):
                return
            game = player.room.game
            if game in ("answer_reveal", "pick_reveal", "questions", "mixed_turns"):
                state = player.act(self.ann, "next")
            elif game == "truth_or_dare":
                turn = self.ann if state["your_turn"] else self.ben
                drawn = self.ann if state["drawn_by_you"] else self.ben
                if state["current"] and state["truths_left"] + state["dares_left"]:
                    try:
                        state = player.act(drawn, "skip")
                        continue
                    except services.Invalid:
                        pass
                state = player.act(turn, "choose", kind="truth" if state["truths_left"] else "dare")
            elif game == "challenge_turns":
                turn = self.ann if state["your_turn"] else self.ben
                state = player.act(turn, "draw")
            if state["finished"] and LEAK not in self.current_text(player):
                state = player.act(self.ann, "reset")
        self.fail("no spicy card came up")


class LoweringTests(ChangeSetup):
    def test_a_spicy_card_on_screen_is_replaced_for_both_in_every_mode(self):
        for mode in GAME_MODES:
            with self.subTest(mode=mode):
                self.start(mode)
                player = Player(self, self.users, mode)
                self.until_spicy_on_screen(player)
                version = player.room.version
                level, notify_room = self.change(self.ben, SWEET)
                self.assertEqual(level, SWEET)
                player.room.refresh_from_db()
                self.assertEqual(player.room.version, version + 1)
                self.assertNotIn(LEAK, json.dumps(player.room.state.get("current")))
                for user in self.users:
                    self.assertNotIn(LEAK, json.dumps(services.snapshot(player.room, user)))
                # Told after the commit, with the new version.
                notify_room.assert_any_call(player.room.pk, version + 1)
                self.assertEqual(RoomEvent.objects.filter(room=player.room).last().kind, "comfort")
                # And the rest of the game stays below the level.
                player.seen = []
                self.assertNotIn(LEAK, Player.play(player))
                set_comfort(self.couple, SPICY, SPICY)
                CoupleMode.objects.filter(couple=self.couple).delete()
                GameRoom.objects.all().delete()

    def test_answers_and_picks_for_a_replaced_card_go_with_it(self):
        for mode, action, payload in [("questions", "answer", {"text": "Secret"}),
                                      ("would", "pick", {"choice": "a"})]:
            with self.subTest(mode=mode):
                self.start(mode)
                player = Player(self, self.users, mode)
                self.until_spicy_on_screen(player)
                player.act(self.ann, action, card=player.room.state["current"]["key"], **payload)
                self.change(self.ann, SWEET)
                view = services.snapshot(GameRoom.objects.get(pk=player.room.pk), self.ann)["state"]
                self.assertIsNone(view.get("my_answer", view.get("my_pick")))
                self.assertNotIn("Secret", json.dumps(GameRoom.objects.get(pk=player.room.pk).state))
                set_comfort(self.couple, SPICY, SPICY)
                CoupleMode.objects.filter(couple=self.couple).delete()

    def test_a_spicy_previous_card_is_forgotten(self):
        self.start("questions")
        player = Player(self, self.users, "questions")
        self.until_spicy_on_screen(player)
        player.act(self.ann, "next")
        self.assertIn(LEAK, json.dumps(player.room.state["previous"]))
        self.change(self.ann, SWEET)
        player.room.refresh_from_db()
        self.assertIsNone(player.room.state["previous"])

    def test_a_sweet_card_on_screen_stays_and_spicy_ones_leave_the_deck(self):
        self.start("questions")
        player = Player(self, self.users, "questions")
        while LEAK in self.current_text(player):
            player.act(self.ann, "next")
        current = player.room.state["current"]
        self.change(self.ben, SWEET)
        player.room.refresh_from_db()
        self.assertEqual(player.room.state["current"], current)
        spicy = {f"q:{pk}" for pk in Question.objects.filter(level=SPICY).values_list("pk", flat=True)}
        spicy |= {f"c:{pk}" for pk in CustomQuestion.objects.exclude(level=SWEET).values_list("pk", flat=True)}
        # The unplayed part; played cards stay behind as keys only.
        self.assertFalse(spicy & set(player.room.state["deck"][player.room.state["position"]:]))

    def test_rooms_of_other_modes_follow_too(self):
        self.start("questions")
        would = Player(self, self.users, "would")  # Kept progress, not the current mode.
        self.change(self.ann, SWEET)
        would.room.refresh_from_db()
        self.assertNotIn(LEAK, json.dumps(would.room.state))

    def test_partners_learn_the_level_never_whose_setting_it_is(self):
        self.start("questions")
        self.change(self.ann, SWEET)
        messages = [call.args for call in self.mode_notify.call_args_list if call.args[2].get("event") == "level"]
        self.assertEqual(sorted(user_id for user_id, _, _ in messages), sorted([self.ann.pk, self.ben.pk]))
        for _, space_id, message in messages:
            self.assertEqual(space_id, self.couple.pk)  # This space's pages only.
            self.assertEqual(message, {"event": "level", "level": SWEET, "mode": "questions"})

    def test_partners_are_told_only_after_the_change_commits(self):
        self.start("questions")
        Player(self, self.users, "questions")
        self.mode_notify.reset_mock()
        with mock.patch("play.services.notify_room") as notify_room, \
                self.captureOnCommitCallbacks(execute=False) as callbacks:
            comfort.set_level(self.ann, self.couple, SWEET)
        self.assertFalse(notify_room.called)
        self.assertFalse(self.mode_notify.called)
        for callback in callbacks:
            callback()
        self.assertTrue(notify_room.called)
        self.assertEqual(len([c for c in self.mode_notify.call_args_list if c.args[2]["event"] == "level"]), 2)

    def test_nothing_changes_while_the_couples_level_stays_the_same(self):
        set_comfort(self.couple, SPICY, SWEET)
        self.start("questions")
        room = Player(self, self.users, "questions").room
        version = room.version
        self.assertEqual(self.change(self.ann, SWEET)[0], SWEET)
        room.refresh_from_db()
        self.assertEqual(room.version, version)
        self.assertFalse([c for c in self.mode_notify.call_args_list if c.args[2].get("event") == "level"])
        self.assertEqual(Membership.objects.get(user=self.ann).comfort, SWEET)

    def test_bad_requests_change_nothing(self):
        with self.assertRaises(comfort.LevelError):
            comfort.set_level(self.ann, self.couple, "extreme")
        cy_space, (cy,) = make_couple("cy@example.com")
        Membership.objects.filter(user=cy).update(left_at="2026-01-01T00:00:00Z")
        with self.assertRaises(comfort.LevelError):
            comfort.set_level(cy, cy_space, SWEET)
        self.assertEqual(Membership.objects.get(user=self.ann).comfort, SPICY)


class SpicyOnlyTests(ChangeSetup):
    def test_dropping_below_spicy_switches_to_questions_and_keeps_spicy_progress(self):
        self.start("spicy")
        spicy = Player(self, self.users, "spicy")
        spicy.act(self.ann, "next")
        spicy.act(self.ann, "answer", card=spicy.room.state["current"]["key"], text="Kept? No")
        before = dict(spicy.room.state)
        mode_version = CoupleMode.objects.get(couple=self.couple).version
        self.change(self.ben, SWEET)
        row = CoupleMode.objects.get(couple=self.couple)
        self.assertEqual((row.mode, row.version), ("questions", mode_version + 1))
        spicy.room.refresh_from_db()
        # Progress kept; the unrevealed answer goes, as on any switch.
        self.assertEqual((spicy.room.state["deck"], spicy.room.state["position"]),
                         (before["deck"], before["position"]))
        self.assertEqual(spicy.room.state["answers"], {})
        with self.assertRaises(services.Locked):
            services.snapshot(spicy.room, self.ann)
        # Back at Spicy, Spicy Only carries on where it was.
        self.change(self.ben, SPICY)
        self.assertEqual(CoupleMode.objects.get(couple=self.couple).mode, "questions")
        spicy.room.refresh_from_db()
        self.assertEqual(spicy.room.state["position"], before["position"])
        self.assertEqual(services.snapshot(spicy.room, self.ann)["state"]["position"], before["position"])

    def test_a_pending_spicy_only_request_is_cancelled(self):
        self.start("questions")
        with self.captureOnCommitCallbacks(execute=True):
            modes.request_switch(self.ann, self.couple, "spicy", CoupleMode.objects.get(couple=self.couple).version)
        self.assertTrue(Notification.objects.filter(user=self.ben, kind=notifications.MODE_REQUESTED,
                                                    read_at__isnull=True).exists())
        self.change(self.ann, SWEET)
        row = CoupleMode.objects.get(couple=self.couple)
        self.assertEqual((row.mode, row.pending_mode, row.requested_by), ("questions", "", None))
        self.assertFalse(Notification.objects.filter(user=self.ben, kind=notifications.MODE_REQUESTED,
                                                     read_at__isnull=True).exists())

    def test_other_pending_requests_stay(self):
        self.start("questions")
        modes.request_switch(self.ann, self.couple, "would", CoupleMode.objects.get(couple=self.couple).version)
        self.change(self.ann, SWEET)
        self.assertEqual(CoupleMode.objects.get(couple=self.couple).pending_mode, "would")


class RaisingTests(ChangeSetup):
    def setUp(self):
        super().setUp()
        set_comfort(self.couple, SWEET, SWEET)

    def test_newly_allowed_cards_join_the_unplayed_part_of_open_games(self):
        for mode in GAME_MODES:
            with self.subTest(mode=mode):
                self.start(mode)
                player = Player(self, self.users, mode)
                current = player.room.state.get("current")
                self.change(self.ann, SPICY)
                self.change(self.ben, SPICY)  # The couple's level rises now.
                player.room.refresh_from_db()
                self.assertEqual(player.room.state.get("current"), current)
                player.seen = []
                self.assertIn(LEAK, Player.play(player))
                set_comfort(self.couple, SWEET, SWEET)
                CoupleMode.objects.filter(couple=self.couple).delete()
                GameRoom.objects.all().delete()

    def test_one_partner_choosing_spicy_alone_changes_nothing(self):
        self.start("questions")
        player = Player(self, self.users, "questions")
        version = player.room.version
        self.assertEqual(self.change(self.ann, SPICY)[0], SWEET)
        player.room.refresh_from_db()
        self.assertEqual(player.room.version, version)
        self.assertNotIn(LEAK, Player.play(player))

    def test_cards_already_played_do_not_come_back(self):
        set_comfort(self.couple, SPICY, SPICY)
        self.start("questions")
        player = Player(self, self.users, "questions")
        for _ in range(3):
            player.act(self.ann, "next")
        played = player.room.state["deck"][:player.room.state["position"]]
        self.change(self.ann, SWEET)
        self.change(self.ann, SPICY)
        player.room.refresh_from_db()
        deck, position = player.room.state["deck"], player.room.state["position"]
        self.assertEqual(deck[:position], played)
        self.assertFalse(set(played) & set(deck[position:]))

    def test_cards_already_drawn_do_not_come_back(self):
        for mode, game_action, pools in [("challenge", "draw", ["pile"]), ("truth", "choose", ["truths", "dares"])]:
            with self.subTest(mode=mode):
                self.start(mode)
                player = Player(self, self.users, mode)
                state = player.look()
                turn = self.ann if state["your_turn"] else self.ben
                payload = {"kind": "truth"} if mode == "truth" else {}
                player.act(turn, game_action, **payload)
                drawn = player.room.state["current"]["key"]
                player.act(self.ben if turn == self.ann else self.ann, game_action, **payload)  # Now played.
                set_comfort(self.couple, SPICY, SWEET)
                self.change(self.ben, SPICY)
                player.room.refresh_from_db()
                held = [key for pool in pools for key in player.room.state[pool]]
                self.assertNotIn(drawn, held)
                self.assertEqual(len(held), len(set(held)))
                set_comfort(self.couple, SWEET, SWEET)
                CoupleMode.objects.filter(couple=self.couple).delete()
                GameRoom.objects.all().delete()

    def test_a_finished_game_opens_again_with_the_new_cards(self):
        self.start("questions")
        player = Player(self, self.users, "questions")
        while not player.room.state["finished"]:
            player.act(self.ann, "next")
        set_comfort(self.couple, SPICY, SWEET)
        self.change(self.ben, SPICY)
        player.room.refresh_from_db()
        self.assertFalse(player.room.state["finished"])
        self.assertIn(LEAK, player.room.state["current"]["text"])


@override_settings(ALLOWED_HOSTS=["me-nd-you.onrender.com"])
class LiveUpdateTests(TransactionTestCase):
    serialized_rollback = True

    def test_the_partners_open_game_shows_the_replacement_at_once(self):
        couple, (ann, ben) = make_couple("ann@example.com", "ben@example.com")
        marked_bank(couple)
        set_comfort(couple, SPICY, SPICY)
        modes.start(ann, couple, "questions")
        room = services.room_for(ann, couple, "answer_reveal", "questions")
        spicy = next(key for key in room.state["deck"] if key.startswith("q:")
                     and Question.objects.get(pk=key[2:]).level == SPICY)
        room.state = dict(room.state, current=services.card_for_question(Question.objects.get(pk=spicy[2:])))
        room.save()
        client = Client()
        client.force_login(ben)
        cookie = f"sessionid={client.cookies['sessionid'].value}".encode()

        async def scenario():
            application = importlib.reload(me_nd_you.asgi).application
            page = WebsocketCommunicator(application, f"/ws/s/{couple.pk}/room/answer_reveal/questions/",
                                         headers=[(b"origin", b"https://me-nd-you.onrender.com"),
                                                  (b"cookie", cookie)])
            connected, _ = await page.connect()
            assert connected
            first = await page.receive_json_from(timeout=2)
            from channels.db import database_sync_to_async
            await database_sync_to_async(comfort.set_level)(ann, couple, SWEET)
            update = await page.receive_json_from(timeout=2)
            await page.disconnect()
            return first, update

        first, update = async_to_sync(scenario)()
        self.assertIn(LEAK, json.dumps(first))  # Spicy while both chose Spicy.
        self.assertEqual(update["version"], first["version"] + 1)
        self.assertNotIn(LEAK, json.dumps(update))


@skipUnless(connection.vendor == "postgresql", "Real concurrency needs PostgreSQL.")
class SimultaneousChangeTests(TransactionTestCase):
    serialized_rollback = True

    def test_a_level_change_racing_next_never_leaves_a_spicy_card(self):
        couple, (ann, ben) = make_couple("ann@example.com", "ben@example.com")
        marked_bank(couple)
        for _ in range(5):
            set_comfort(couple, SPICY, SPICY)
            CoupleMode.objects.filter(couple=couple).delete()
            GameRoom.objects.filter(couple=couple).delete()
            modes.start(ann, couple, "questions")
            room = services.room_for(ann, couple, "answer_reveal", "questions")
            barrier = threading.Barrier(2)

            def press():
                try:
                    barrier.wait()
                    services.apply_action(ann, room.pk, "next", room.version, str(uuid.uuid4()))
                except services.PlayError:
                    pass
                finally:
                    connection.close()

            def lower():
                try:
                    barrier.wait()
                    comfort.set_level(ben, couple, SWEET)
                finally:
                    connection.close()

            threads = [threading.Thread(target=press), threading.Thread(target=lower)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            stored = GameRoom.objects.get(pk=room.pk)
            self.assertNotIn(LEAK, json.dumps(stored.state.get("current")))
            upcoming = stored.state["deck"][stored.state["position"]:]
            for key in upcoming:
                kind, pk = key.split(":")
                model = Question if kind == "q" else CustomQuestion
                self.assertEqual(model.objects.get(pk=pk).level, SWEET, key)
