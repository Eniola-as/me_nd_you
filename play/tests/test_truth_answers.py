"""Answering a truth in Truth or Dare (owner, 2026-11-26). The player whose
truth it is types an answer for the partner, once, with no editing, or taps
"Said it out loud". The partner sees a typed answer as soon as it's sent,
and both can react with one emoji each. The answer goes when the next card
is drawn, on Reset, when the mode is left and when the space closes; it is
never in the game history, notifications or push. Nothing blocks the game:
the partner can always draw the next card."""

import uuid
from unittest import mock

from django.test import TestCase, TransactionTestCase, override_settings

from accounts.export import export_for
from chat.tests import make_couple, with_chat_key
from couples import services as couples
from notifications import services as notifications
from notifications.models import Notification
from play import modes, services
from play.games import ActionInvalid, TruthOrDareGame
from play.models import RoomEvent
from play.tests import test_consumers as sockets

GAME = TruthOrDareGame()
CARDS = (
    [{"key": f"t{n}", "text": f"Truth: Question {n}?", "mode": "truth", "kind": "truth", "custom": False}
     for n in range(4)]
    + [{"key": f"d{n}", "text": f"Dare: Do thing {n}.", "mode": "truth", "kind": "dare", "custom": False}
       for n in range(3)]
)


class EngineSetup(TestCase):
    def setUp(self):
        self.state = GAME.start(CARDS, 7)
        self.player = self.state["turn"]
        self.partner = 3 - self.player

    def act(self, state, slot, action, **payload):
        return GAME.apply(state, action, slot, CARDS, payload=payload)

    def truth(self):
        state = self.act(self.state, self.player, "choose", kind="truth")
        return state, state["current"]["key"]


class RespondTests(EngineSetup):
    def test_the_player_types_an_answer_and_the_partner_sees_it_straight_away(self):
        state, card = self.truth()
        state = self.act(state, self.player, "respond", card=card, text="  My honest answer  ")
        theirs = GAME.view(state, self.partner)["response"]
        self.assertEqual(theirs, {"text": "My honest answer", "aloud": False, "by_you": False})
        self.assertTrue(GAME.view(state, self.player)["response"]["by_you"])

    def test_said_it_out_loud(self):
        state, card = self.truth()
        state = self.act(state, self.player, "respond", card=card, aloud=True)
        self.assertEqual(GAME.view(state, self.partner)["response"], {"text": None, "aloud": True, "by_you": False})

    def test_no_answer_yet(self):
        state, _ = self.truth()
        self.assertIsNone(GAME.view(state, self.partner)["response"])

    def test_only_the_player_whose_truth_it_is_answers(self):
        state, card = self.truth()
        with self.assertRaisesMessage(ActionInvalid, "Only the player whose truth it is can answer it."):
            self.act(state, self.partner, "respond", card=card, text="Not mine")

    def test_sent_once_with_no_editing(self):
        state, card = self.truth()
        state = self.act(state, self.player, "respond", card=card, text="First")
        for payload in ({"text": "Changed"}, {"aloud": True}):
            with self.assertRaisesMessage(ActionInvalid, "You've already answered this one."):
                self.act(state, self.player, "respond", card=card, **payload)

    def test_dares_are_not_answered_this_way(self):
        state = self.act(self.state, self.player, "choose", kind="dare")
        with self.assertRaisesMessage(ActionInvalid, "Only truths are answered."):
            self.act(state, self.player, "respond", card=state["current"]["key"], text="Did it")

    def test_an_answer_for_a_card_that_moved_on_is_refused(self):
        state, card = self.truth()
        state = self.act(state, self.player, "skip")
        with self.assertRaisesMessage(ActionInvalid, "That card has moved on."):
            self.act(state, self.player, "respond", card=card, text="Late")

    def test_answers_need_1_to_500_characters(self):
        state, card = self.truth()
        for text in ("", "   ", "x" * 501, None, 5):
            with self.assertRaises(ActionInvalid):
                self.act(state, self.player, "respond", card=card, text=text)
        self.act(state, self.player, "respond", card=card, text="x" * 500)

    def test_no_card_no_answer(self):
        with self.assertRaisesMessage(ActionInvalid, "There's no card to answer."):
            self.act(self.state, self.player, "respond", card=None, text="Hi")

    def test_an_answered_truth_cant_be_skipped(self):
        state, card = self.truth()
        state = self.act(state, self.player, "respond", card=card, aloud=True)
        with self.assertRaisesMessage(ActionInvalid, "You've already answered this one."):
            self.act(state, self.player, "skip")


class ReactionTests(EngineSetup):
    def answered(self):
        state, card = self.truth()
        return self.act(state, self.player, "respond", card=card, text="Answer"), card

    def test_both_can_react_once_each(self):
        state, card = self.answered()
        state = self.act(state, self.partner, "react", card=card, emoji="😍")
        state = self.act(state, self.player, "react", card=card, emoji="😂")
        self.assertEqual(GAME.view(state, self.partner)["reactions"], {"me": "😍", "partner": "😂"})
        self.assertEqual(GAME.view(state, self.player)["reactions"], {"me": "😂", "partner": "😍"})
        state = self.act(state, self.partner, "react", card=card, emoji=None)
        self.assertEqual(GAME.view(state, self.partner)["reactions"], {"me": None, "partner": "😂"})

    def test_only_a_typed_answer_gets_reactions(self):
        state, card = self.truth()
        with self.assertRaisesMessage(ActionInvalid, "You can react once a typed answer is there."):
            self.act(state, self.partner, "react", card=card, emoji="😍")
        state = self.act(state, self.player, "respond", card=card, aloud=True)
        with self.assertRaisesMessage(ActionInvalid, "You can react once a typed answer is there."):
            self.act(state, self.partner, "react", card=card, emoji="😍")

    def test_a_single_emoji_only(self):
        state, card = self.answered()
        for emoji in ("😍😍", "nice", ""):
            with self.assertRaises(ActionInvalid):
                self.act(state, self.partner, "react", card=card, emoji=emoji)

    def test_a_reaction_for_a_card_that_moved_on_is_refused(self):
        state, card = self.answered()
        state = self.act(state, self.partner, "choose", kind="truth")
        with self.assertRaises(ActionInvalid):
            self.act(state, self.partner, "react", card=card, emoji="😍")


class ClearingTests(EngineSetup):
    def answered(self):
        state, card = self.truth()
        state = self.act(state, self.player, "respond", card=card, text="Gone soon")
        return self.act(state, self.partner, "react", card=card, emoji="😍")

    def assert_cleared(self, state):
        self.assertNotIn("Gone soon", str(state))
        self.assertNotIn("😍", str(state))
        self.assertIsNone(GAME.view(state, self.partner)["response"])

    def test_the_partner_can_always_draw_the_next_card_and_that_clears_it(self):
        state, _ = self.truth()  # Not answered: the partner isn't stuck.
        self.act(state, self.partner, "choose", kind="dare")
        self.assert_cleared(self.act(self.answered(), self.partner, "choose", kind="dare"))

    def test_reset_clears_it(self):
        self.assert_cleared(self.act(self.answered(), self.player, "reset"))

    def test_leaving_the_mode_or_closing_clears_it(self):
        self.assert_cleared(GAME.forget_answers(self.answered()))

    def test_forgetting_an_untouched_game_changes_nothing(self):
        self.assertEqual(GAME.forget_answers(self.state), self.state)

    def test_a_card_replaced_by_a_comfort_change_takes_its_answer(self):
        state = self.answered()
        allowed = [card for card in CARDS if card["key"] != state["current"]["key"]]
        self.assert_cleared(GAME.refit(state, allowed, seed=1))


@with_chat_key
class RoomTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        for user in (self.ann, self.ben):
            from accounts.consents import CONSENT_KINDS, record_consents
            record_consents(user, CONSENT_KINDS)
        patcher = mock.patch("play.modes.notify")
        patcher.start()
        self.addCleanup(patcher.stop)
        modes.start(self.ann, self.couple, "truth")
        self.room = services.room_for(self.ann, self.couple, "truth_or_dare", "truth")
        first = self.room.state["turn"]
        self.player, self.partner = (self.ann, self.ben) if first == 1 else (self.ben, self.ann)

    def act(self, user, action, request_id=None, **payload):
        self.room.refresh_from_db()
        services.apply_action(user, self.room.pk, action, self.room.version, request_id or str(uuid.uuid4()),
                              payload)
        self.room.refresh_from_db()

    def truth(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.act(self.player, "choose", kind="truth")
        return self.room.state["current"]["key"]

    def notes(self, user):
        return list(Notification.objects.filter(user=user, read_at__isnull=True).values_list("kind", flat=True))

    def test_the_partner_sees_the_answer_in_their_next_update(self):
        card = self.truth()
        self.act(self.player, "respond", card=card, text="Over the server")
        self.assertEqual(services.snapshot(self.room, self.partner)["state"]["response"]["text"], "Over the server")

    def test_a_retried_request_is_applied_once(self):
        card = self.truth()
        request = str(uuid.uuid4())
        self.act(self.player, "respond", request_id=request, card=card, text="Once")
        version = self.room.version
        services.apply_action(self.player, self.room.pk, "respond", version - 1, request, {"card": card, "text": "Once"})
        self.room.refresh_from_db()
        self.assertEqual(self.room.version, version)

    def test_an_answer_based_on_an_old_version_is_refused(self):
        card = self.truth()
        with self.assertRaises(services.Stale):
            services.apply_action(self.player, self.room.pk, "respond", self.room.version - 1,
                                  str(uuid.uuid4()), {"card": card, "text": "Old"})

    def test_answer_text_and_reactions_never_reach_the_game_history(self):
        card = self.truth()
        self.act(self.player, "respond", card=card, text="Private words")
        self.act(self.partner, "react", card=card, emoji="😍")
        payloads = str(list(RoomEvent.objects.filter(room=self.room).values_list("payload", flat=True)))
        self.assertNotIn("Private words", payloads)
        self.assertNotIn("😍", payloads)

    def test_the_partner_is_notified_without_the_text(self):
        card = self.truth()
        with mock.patch("notifications.push.notify_user") as push, self.captureOnCommitCallbacks(execute=True):
            self.act(self.player, "respond", card=card, text="Secret text")
        self.assertEqual(self.notes(self.partner), [notifications.TRUTH_ANSWERED])
        self.assertEqual(self.notes(self.player), [])
        self.assertEqual(notifications.PUSH_TEXT[notifications.TRUTH_ANSWERED], "Your partner answered their truth.")
        note = Notification.objects.get(user=self.partner)
        described = notifications.describe(note, self.player.display_name)
        self.assertEqual(described, {"text": f"{self.player.display_name} answered their truth in Truth or Dare",
                                     "url": f"/s/{self.couple.pk}/play/?mode=truth"})
        self.assertNotIn("Secret text", str(push.call_args) + str(described))

    def test_opening_the_game_marks_it_read(self):
        from django.test import Client
        card = self.truth()
        self.act(self.player, "respond", card=card, text="Answer")
        client = Client()
        client.force_login(self.partner)
        client.get(f"/s/{self.couple.pk}/play/?mode=truth")
        self.assertEqual(self.notes(self.partner), [])

    def test_said_out_loud_notifies_nobody(self):
        card = self.truth()
        self.act(self.player, "respond", card=card, aloud=True)
        self.assertEqual(self.notes(self.partner), [])

    def test_the_notification_goes_once_the_card_moves_on(self):
        card = self.truth()
        self.act(self.player, "respond", card=card, text="Answer")
        self.act(self.partner, "choose", kind="dare")
        self.assertEqual(self.notes(self.partner), [])

    def test_leaving_the_mode_clears_the_answer(self):
        card = self.truth()
        self.act(self.player, "respond", card=card, text="Left behind")
        modes.request_switch(self.ann, self.couple, "questions", modes.snapshot(self.couple, self.ann)["version"])
        modes.respond(self.ben, self.couple, True, modes.snapshot(self.couple, self.ben)["version"])
        self.room.refresh_from_db()
        self.assertNotIn("Left behind", str(self.room.state))

    def test_closing_the_space_clears_the_answer(self):
        card = self.truth()
        self.act(self.player, "respond", card=card, text="Closed away")
        couples.close_couple(self.ann, self.couple)
        self.room.refresh_from_db()
        self.assertNotIn("Closed away", str(self.room.state))

    def test_the_play_page_has_the_truth_panel(self):
        from django.test import Client
        client = Client()
        client.force_login(self.ann)
        html = client.get(f"/s/{self.couple.pk}/play/?mode=truth").content.decode()
        for part in ('id="truth-panel"', 'id="truthSendBtn"', "Said it out loud", "js/turn-answers"):
            self.assertIn(part, html)

    def test_both_exports_show_the_answer_only_while_it_is_on_screen(self):
        card = self.truth()
        self.act(self.player, "respond", card=card, text="Exported once")
        for user in (self.ann, self.ben):
            self.assertIn("Exported once", str(export_for(user)))
        self.act(self.partner, "choose", kind="dare")
        self.assertNotIn("Exported once", str(export_for(self.ann)))


@override_settings(ALLOWED_HOSTS=["me-nd-you.onrender.com"])
class TruthSocketTests(TransactionTestCase):
    """Over the WebSocket: the partner's open page gets the typed answer at once."""

    serialized_rollback = True
    PATH = "/ws/room/truth_or_dare/truth/"
    run_async = sockets.RoomSocketTests.run_async
    page = staticmethod(sockets.RoomSocketTests.page)
    open = sockets.RoomSocketTests.open
    latest_state = sockets.RoomSocketTests.latest_state

    def setUp(self):
        self.couple, (self.ann, self.ben) = sockets.make_couple("ann@example.com", "ben@example.com")
        self.cookies = {"ann": sockets.cookie_for(self.ann), "ben": sockets.cookie_for(self.ben)}
        with mock.patch("play.modes.notify"):
            modes.start(self.ann, self.couple, "truth")

    def test_the_partner_sees_the_typed_answer_straight_away(self):
        async def scenario(app):
            (a, sa), (b, _) = await self.open(app, "ann", self.PATH), await self.open(app, "ben", self.PATH)
            player, partner = (a, b) if sa["state"]["your_turn"] else (b, a)
            await player.send_json_to(sockets.action("choose", sa["version"], payload={"kind": "truth"}))
            drawn, _ = await self.latest_state(player)
            card = drawn["state"]["current"]["key"]
            await player.send_json_to(sockets.action("respond", drawn["version"],
                                                     payload={"card": card, "text": "Live answer"}))
            mine, _ = await self.latest_state(player)
            theirs, _ = await self.latest_state(partner)
            await a.disconnect(); await b.disconnect()
            return mine, theirs

        mine, theirs = self.run_async(scenario)
        self.assertEqual(theirs["state"]["response"], {"text": "Live answer", "aloud": False, "by_you": False})
        self.assertTrue(mine["state"]["response"]["by_you"])
