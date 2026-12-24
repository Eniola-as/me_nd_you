"""At night only chat messages buzz; the rest waits for one morning push."""

import datetime
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings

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
