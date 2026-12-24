"""At night only chat messages buzz; the rest waits for one morning push."""

import datetime
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings

from chat import presence
from chat.tests import make_couple
from notifications import push, services
from notifications.models import Notification

NIGHT = datetime.datetime(2026, 12, 24, 1, tzinfo=datetime.timezone.utc)  # 02:00 in Lagos.
MORNING = NIGHT + datetime.timedelta(hours=6, minutes=10)


@override_settings(VAPID_PUBLIC_KEY="x", VAPID_PRIVATE_KEY="y")
class NightTests(TestCase):
    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.ben.time_zone = "Africa/Lagos"
        self.ben.save()
        patcher = mock.patch("notifications.push.send_text", return_value=True)
        self.sent = patcher.start()
        self.addCleanup(patcher.stop)

    def tell(self, *kinds, now=NIGHT):
        with mock.patch("django.utils.timezone.now", return_value=now), self.captureOnCommitCallbacks(execute=True):
            for kind in kinds:
                services.notify_partner(self.ann, self.couple.pk, kind, "ayo" if kind == services.YOUR_TURN else "")

    def bodies(self):
        return [call.args[1] for call in self.sent.call_args_list]

    def test_one_push_in_the_morning_for_what_is_still_unread(self):
        self.tell(services.YOUR_TURN, services.THANKED, services.WIN_SHARED)
        self.assertEqual(self.bodies(), [])
        self.assertEqual(push.send_held(now=NIGHT), 0)
        services.mark_read(self.ben, kind=services.WIN_SHARED)
        self.assertEqual((push.send_held(now=MORNING), push.send_held(now=MORNING)), (1, 0))
        self.assertEqual(self.bodies(), ["A few things happened while you slept."])

    def test_a_single_one_says_what_it_is(self):
        self.tell(services.YOUR_TURN)
        push.send_held(now=MORNING)
        self.assertEqual(self.bodies(), ["Your partner played. Your turn."])
        self.assertEqual(self.sent.call_args.args[2], f"/s/{self.couple.pk}/play/?mode=ayo")

    def test_nothing_if_they_have_seen_it_and_chat_never_waits(self):
        self.tell(services.THANKED, services.CHAT)
        self.assertEqual(self.bodies(), ["Your partner sent you a message."])
        Notification.objects.update(read_at=NIGHT)
        self.assertEqual(push.send_held(now=MORNING), 0)

    def test_by_day_it_goes_at_once(self):
        self.tell(services.THOUGHT, now=MORNING)
        self.assertEqual(self.bodies(), ["Your partner is thinking of you."])


@override_settings(VAPID_PUBLIC_KEY="x", VAPID_PRIVATE_KEY="y")
class AlertAgainTests(TestCase):
    """A phone that was off or without data misses an alert. The one unread
    note must not silence that kind for good (jury round 4, 2026-12-24)."""

    DAY = NIGHT + datetime.timedelta(hours=10)
    setUp, tell, bodies = NightTests.setUp, NightTests.tell, NightTests.bodies

    def test_a_later_message_alerts_again_after_a_while(self):
        self.tell(services.CHAT, now=self.DAY)
        self.tell(services.CHAT, now=self.DAY + datetime.timedelta(hours=1))
        self.assertEqual(len(self.bodies()), 1)  # Ten messages in a row are still one alert.
        self.tell(services.CHAT, now=self.DAY + datetime.timedelta(hours=7))
        self.assertEqual(len(self.bodies()), 2)
        self.tell(services.CHAT, now=self.DAY + datetime.timedelta(hours=8))
        self.assertEqual(len(self.bodies()), 2)

    def test_one_that_came_while_they_were_here_does_not_silence_the_next(self):
        presence.join(self.ben.pk, self.couple.pk, "a-page")
        self.addCleanup(presence.reset)
        self.tell(services.YOUR_TURN, now=self.DAY)
        self.assertEqual(self.bodies(), [])
        presence.leave(self.ben.pk, self.couple.pk, "a-page")
        self.tell(services.YOUR_TURN, now=self.DAY + datetime.timedelta(minutes=5))
        self.assertEqual(len(self.bodies()), 1)
