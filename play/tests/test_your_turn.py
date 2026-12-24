"""Playing at different times (jury round 1, 2026-12-24): Would You Rather
and Who Knows Who Best tell the other player it's their turn, and whoever
played first that it's revealed. One unread alert at most, no content, and
nothing for the person who is playing."""

import uuid

from django.test import TestCase, override_settings

from chat.tests import make_couple
from notifications import services as notifications
from notifications.models import Notification
from play import modes, services
from play.tests.test_who_knows_play import make_bank


class YourTurnTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")

    def act(self, user, action, payload=None):
        room = services.apply_action(user, self.room.pk, action, self.room.version, str(uuid.uuid4()), payload)
        self.room = room
        return room.state

    def unread(self, user):
        return sorted(Notification.objects.filter(user=user, read_at__isnull=True).values_list("kind", flat=True))

    def test_would_you_rather(self):
        modes.start(self.ann, self.couple, "would")
        self.room = services.room_for(self.ann, self.couple, "pick_reveal", "would")
        card = self.room.state["current"]["key"]
        self.act(self.ann, "pick", {"card": card, "choice": "a"})
        self.act(self.ann, "pick", {"card": card, "choice": "b"})  # Changed their mind: still one alert.
        self.assertEqual((self.unread(self.ann), self.unread(self.ben)), ([], ["your_turn"]))
        self.act(self.ben, "pick", {"card": card, "choice": "a"})
        self.assertEqual((self.unread(self.ann), self.unread(self.ben)), (["answers_revealed"], []))
        self.act(self.ann, "next")
        self.assertEqual(self.unread(self.ann), [])

    @override_settings(WHO_KNOWS_ALERTS=True)  # Off until the owner turns it on.
    def test_who_knows_who_best(self):
        make_bank()
        modes.start(self.ann, self.couple, "who_knows")
        self.room = services.room_for(self.ann, self.couple, "who_knows", "who_knows")
        state = self.act(self.ann, "start")
        self.assertEqual(self.unread(self.ben), [])  # Starting isn't a turn taken.
        subject = state["current"]["subject"]
        slot = {self.ann: "1", self.ben: "2"}
        send = lambda user: self.act(user, "submit", {  # noqa: E731
            "card": self.room.state["current"]["key"], ("answer" if slot[user] == subject else "guess"): 0})
        send(self.ann)
        self.assertEqual((self.unread(self.ann), self.unread(self.ben)), ([], ["your_turn"]))
        send(self.ben)
        self.assertEqual((self.unread(self.ann), self.unread(self.ben)), (["answers_revealed"], []))

    def test_the_text_and_link_hold_no_content(self):
        notifications.notify_partner(self.ann, self.couple.pk, notifications.YOUR_TURN, "who_knows")
        item = notifications.recent(self.ben, self.couple)[0]
        self.assertTrue(item["text"].endswith("played in Who Knows Who Best. Your turn."))
        self.assertEqual(item["url"], f"/s/{self.couple.pk}/play/?mode=who_knows")
        self.assertEqual(notifications.PUSH_TEXT_FRIENDS["your_turn"], "Your friend played. Your turn.")
