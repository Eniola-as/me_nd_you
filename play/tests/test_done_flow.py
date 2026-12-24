"""Doing a dare or a challenge (owner, 2026-11-26), in Truth or Dare and
Challenge Mode. The player taps Done; the partner answers "Yes, they did
it" or "Not yet", and "Not yet" sends it back. Skip works as before until
the partner says yes. Nothing waits on anyone: whoever's turn it is can
always draw the next card (the page asks first), and an offline partner
gets a push. No timer and no automatic yes: nothing is scored."""

import uuid
from unittest import mock

from django.test import Client, TestCase

from accounts.consents import CONSENT_KINDS, record_consents
from chat.tests import make_couple
from notifications import services as notifications
from notifications.models import Notification
from play import modes, services
from play.games import ActionInvalid, ChallengeTurnsGame, TruthOrDareGame

TOD_CARDS = (
    [{"key": f"t{n}", "text": f"Truth: Question {n}?", "mode": "truth", "kind": "truth", "custom": False}
     for n in range(3)]
    + [{"key": f"d{n}", "text": f"Dare: Do thing {n}.", "mode": "truth", "kind": "dare", "custom": False}
       for n in range(4)]
)
CHALLENGE_CARDS = [{"key": f"c{n}", "text": f"Challenge {n}.", "mode": "challenge", "kind": "", "custom": False}
                   for n in range(4)]


class DoneEngineTests:
    """The same rules for both games (mixed into a TestCase below)."""

    def setUp(self):
        self.state = self.GAME.start(self.CARDS, 7)
        self.player = self.state["turn"]
        self.partner = 3 - self.player

    def act(self, state, slot, action, **payload):
        return self.GAME.apply(state, action, slot, self.CARDS, payload=payload)

    def drawn(self):
        state = self.act(self.state, self.player, *self.DRAW)
        return state, state["current"]["key"]

    def view(self, state, slot):
        return self.GAME.view(state, slot)["done"]

    def test_done_then_yes(self):
        state, card = self.drawn()
        self.assertIsNone(self.view(state, self.partner))
        state = self.act(state, self.player, "done", card=card)
        self.assertEqual((self.view(state, self.player), self.view(state, self.partner)), ("claimed", "claimed"))
        state = self.act(state, self.partner, "confirm", card=card, verdict="yes")
        self.assertEqual(self.view(state, self.player), "confirmed")

    def test_not_yet_sends_it_back(self):
        state, card = self.drawn()
        state = self.act(state, self.player, "done", card=card)
        state = self.act(state, self.partner, "confirm", card=card, verdict="not_yet")
        self.assertEqual(self.view(state, self.player), "not_yet")
        state = self.act(state, self.player, "done", card=card)
        self.assertEqual(self.view(state, self.partner), "claimed")

    def test_only_the_player_whose_card_it_is_taps_done(self):
        state, card = self.drawn()
        with self.assertRaisesMessage(ActionInvalid, "Only the player whose card it is can mark it done."):
            self.act(state, self.partner, "done", card=card)

    def test_only_the_partner_confirms(self):
        state, card = self.drawn()
        state = self.act(state, self.player, "done", card=card)
        with self.assertRaisesMessage(ActionInvalid, "Your partner confirms this one."):
            self.act(state, self.player, "confirm", card=card, verdict="yes")

    def test_nothing_to_confirm_before_done_or_twice(self):
        state, card = self.drawn()
        with self.assertRaisesMessage(ActionInvalid, "There's nothing to confirm yet."):
            self.act(state, self.partner, "confirm", card=card, verdict="yes")
        state = self.act(state, self.player, "done", card=card)
        state = self.act(state, self.partner, "confirm", card=card, verdict="yes")
        with self.assertRaisesMessage(ActionInvalid, "There's nothing to confirm yet."):
            self.act(state, self.partner, "confirm", card=card, verdict="not_yet")

    def test_done_twice_waits_for_the_partner(self):
        state, card = self.drawn()
        state = self.act(state, self.player, "done", card=card)
        with self.assertRaisesMessage(ActionInvalid, "Waiting for your partner to confirm."):
            self.act(state, self.player, "done", card=card)
        state = self.act(state, self.partner, "confirm", card=card, verdict="yes")
        with self.assertRaisesMessage(ActionInvalid, "Your partner already confirmed it."):
            self.act(state, self.player, "done", card=card)

    def test_a_verdict_is_yes_or_not_yet(self):
        state, card = self.drawn()
        state = self.act(state, self.player, "done", card=card)
        for verdict in ("maybe", None, True):
            with self.assertRaisesMessage(ActionInvalid, "Choose yes or not yet."):
                self.act(state, self.partner, "confirm", card=card, verdict=verdict)

    def test_a_tap_for_a_card_that_moved_on_is_refused(self):
        state, card = self.drawn()
        state = self.act(state, self.player, "skip")
        with self.assertRaisesMessage(ActionInvalid, "That card has moved on."):
            self.act(state, self.player, "done", card=card)

    def test_skip_works_until_the_partner_says_yes(self):
        state, card = self.drawn()
        state = self.act(state, self.player, "done", card=card)
        skipped = self.act(state, self.player, "skip")
        self.assertIsNone(self.view(skipped, self.partner))  # A fresh card.
        state = self.act(state, self.partner, "confirm", card=card, verdict="yes")
        with self.assertRaisesMessage(ActionInvalid, "It's done: your partner confirmed it."):
            self.act(state, self.player, "skip")

    def test_the_next_card_can_always_be_drawn_and_starts_fresh(self):
        state, card = self.drawn()
        state = self.act(state, self.player, "done", card=card)  # Not confirmed: nobody waits.
        state = self.act(state, self.partner, *self.DRAW)
        self.assertIsNone(self.view(state, self.partner))

    def test_reset_leaving_and_closing_clear_it(self):
        state, card = self.drawn()
        state = self.act(state, self.player, "done", card=card)
        self.assertNotIn("done", self.GAME.forget_answers(state))
        self.assertIsNone(self.view(self.act(state, self.player, "reset"), self.partner))

    def test_forgetting_an_untouched_game_changes_nothing(self):
        self.assertEqual(self.GAME.forget_answers(self.state), self.state)

    def test_a_card_replaced_by_a_comfort_change_starts_fresh(self):
        state, card = self.drawn()
        state = self.act(state, self.player, "done", card=card)
        refitted = self.GAME.refit(state, [c for c in self.CARDS if c["key"] != card], seed=1)
        self.assertIsNone(self.view(refitted, self.partner))


class TruthOrDareDoneTests(DoneEngineTests, TestCase):
    GAME, CARDS, DRAW = TruthOrDareGame(), TOD_CARDS, ("choose",)

    def act(self, state, slot, action, **payload):
        if action == "choose":
            payload = payload or {"kind": "dare"}
        return super().act(state, slot, action, **payload)

    def test_truths_are_answered_not_done(self):
        state = self.act(self.state, self.player, "choose", kind="truth")
        with self.assertRaisesMessage(ActionInvalid, "Only dares and challenges are marked done."):
            self.act(state, self.player, "done", card=state["current"]["key"])


class ChallengeDoneTests(DoneEngineTests, TestCase):
    GAME, CARDS, DRAW = ChallengeTurnsGame(), CHALLENGE_CARDS, ("draw",)


class RoomTests(TestCase):
    mode, game, draw = "truth", "truth_or_dare", ("choose", {"kind": "dare"})

    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        for user in (self.ann, self.ben):
            record_consents(user, CONSENT_KINDS)
        patcher = mock.patch("play.modes.notify")
        patcher.start()
        self.addCleanup(patcher.stop)
        modes.start(self.ann, self.couple, self.mode)
        self.room = services.room_for(self.ann, self.couple, self.game, self.mode)
        first = self.room.state["turn"]
        self.player, self.partner = (self.ann, self.ben) if first == 1 else (self.ben, self.ann)

    def act(self, user, action, request_id=None, **payload):
        self.room.refresh_from_db()
        with mock.patch("notifications.push.notify_user") as self.push, self.captureOnCommitCallbacks(execute=True):
            services.apply_action(user, self.room.pk, action, self.room.version, request_id or str(uuid.uuid4()),
                                  payload)
        self.room.refresh_from_db()

    def drawn(self, user=None):
        name, payload = self.draw
        self.act(user or self.player, name, **payload)
        return self.room.state["current"]["key"]

    def notes(self, user):
        return list(Notification.objects.filter(user=user, read_at__isnull=True).values_list("kind", flat=True))

    def test_each_step_notifies_the_other_without_any_text(self):
        card = self.drawn()
        self.act(self.player, "done", card=card)
        self.assertEqual(self.notes(self.partner), [notifications.DONE_CLAIMED])
        self.assertNotIn(self.room.state["current"]["text"], str(self.push.call_args))
        self.act(self.partner, "confirm", card=card, verdict="not_yet")
        self.assertEqual(self.notes(self.partner), [])  # Answered.
        self.assertEqual(self.notes(self.player), [notifications.DONE_NOT_YET])
        self.act(self.player, "done", card=card)
        self.assertEqual(self.notes(self.player), [])
        self.act(self.partner, "confirm", card=card, verdict="yes")
        self.assertEqual(self.notes(self.player), [notifications.DONE_CONFIRMED])

    def test_the_wording(self):
        self.assertEqual(notifications.PUSH_TEXT[notifications.DONE_CLAIMED], "Your partner says they did it. Did they?")
        self.assertEqual(notifications.PUSH_TEXT[notifications.DONE_NOT_YET], "Your partner says not yet.")
        self.assertEqual(notifications.PUSH_TEXT[notifications.DONE_CONFIRMED], "Your partner confirmed it.")
        card = self.drawn()
        self.act(self.player, "done", card=card)
        note = Notification.objects.get(user=self.partner)
        self.assertEqual(notifications.describe(note, "Ann"),
                         {"text": f"Ann says they did it in {modes.LABELS[self.mode]}", "url": f"/s/{self.couple.pk}/play/?mode={self.mode}"})

    def test_notifications_go_once_the_card_moves_on(self):
        card = self.drawn()
        self.act(self.player, "done", card=card)
        self.drawn(self.partner)
        self.assertEqual(self.notes(self.partner), [])

    def test_opening_the_game_marks_them_read(self):
        card = self.drawn()
        self.act(self.player, "done", card=card)
        client = Client()
        client.force_login(self.partner)
        client.get(f"/s/{self.couple.pk}/play/?mode={self.mode}")
        self.assertEqual(self.notes(self.partner), [])

    def test_a_retried_tap_is_applied_once(self):
        card = self.drawn()
        request = str(uuid.uuid4())
        self.act(self.player, "done", request_id=request, card=card)
        version = self.room.version
        services.apply_action(self.player, self.room.pk, "done", version - 1, request, {"card": card})
        self.room.refresh_from_db()
        self.assertEqual(self.room.version, version)

    def test_a_tap_based_on_an_old_version_is_refused(self):
        card = self.drawn()
        with self.assertRaises(services.Stale):
            services.apply_action(self.player, self.room.pk, "done", self.room.version - 1,
                                  str(uuid.uuid4()), {"card": card})

    def test_the_play_page_has_the_buttons(self):
        client = Client()
        client.force_login(self.ann)
        html = client.get(f"/s/{self.couple.pk}/play/?mode={self.mode}").content.decode()
        for part in ('id="done-panel"', ">I did it<", ">Yes, they did it<", ">Not yet<"):
            self.assertIn(part, html)


class ChallengeRoomTests(RoomTests):
    mode, game, draw = "challenge", "challenge_turns", ("draw", {})
