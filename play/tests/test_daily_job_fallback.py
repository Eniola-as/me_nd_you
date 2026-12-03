"""Backup trigger for the Daily Question's hourly job (checkpoint 7b; owner,
2026-12-02, option A): the first request after each hour starts the job in
the background, as the account purge runs on traffic.

- It never slows the request: the job runs in another thread.
- At most once an hour per process (the cache lock), and only one run at a
  time, whether it was started by traffic or by the GitHub trigger.
- Safe when both fire in the same hour: nothing is sent twice.
- Never on the /internal/ triggers; an error never reaches the request.
- Counts "ready" reminders skipped as too late (aggregate only), for the
  first week live."""

import datetime
import threading
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from chat.tests import with_chat_key
from couples import services as couples
from couples.models import Couple
from game.audience import FRIENDS_OK
from game.levels import SWEET
from game.models import DAILY, Question
from play import daily, daily_push, days
from play.models import DailyHeldTurn, DailyPush

LAGOS = ZoneInfo("Africa/Lagos")
TOKEN = "t" * 43


def lagos(*parts):
    return datetime.datetime(*parts, tzinfo=LAGOS)


class Inline:
    """Runs a "background" job straight away, so tests can see its effects."""

    def __init__(self):
        self.started = []

    def __call__(self, fn):
        self.started.append(fn)
        # The job closes its own thread's connections when it ends; run inline,
        # that would be the test's connection (PostgreSQL then fails every
        # later test in the class; SQLite's in-memory test database ignores it).
        with mock.patch.object(daily_push.connections, "close_all"):
            fn()


def free_the_lock():
    """A test that stubs start_thread leaves the run lock taken."""
    if daily_push._running.locked():
        daily_push._running.release()


@with_chat_key
@override_settings(DAILY_JOB_ON_TRAFFIC=True)
class Setup(TestCase):
    def setUp(self):
        free_the_lock()
        self.addCleanup(free_the_lock)
        cache.clear()
        Question.objects.filter(mode=DAILY).delete()
        Question.objects.create(text="Daily?", mode=DAILY, depth=1, level=SWEET, audience=FRIENDS_OK, stage="any")
        self.ann = get_user_model().objects.create_user(email="ann@example.com", password="a-long-passphrase-1")
        self.ben = get_user_model().objects.create_user(email="ben@example.com", password="a-long-passphrase-1")
        self.couple = couples.create_couple(self.ann)
        couples.redeem_invitation(self.ben, couples.create_invitation(self.ann, self.couple))
        Couple.objects.filter(pk=self.couple.pk).update(day_zone="Africa/Lagos")
        self.couple.refresh_from_db()
        self.sent = []
        patcher = mock.patch("notifications.push.send_text",
                             side_effect=lambda user_id, body, url, tag: self.sent.append((user_id, body)) or True)
        patcher.start()
        self.addCleanup(patcher.stop)


class TrafficTests(Setup):
    def test_a_request_starts_the_job_in_the_background(self):
        with mock.patch.object(daily_push, "start_thread") as start:
            response = Client().get("/accounts/login/")
        self.assertEqual(response.status_code, 200)
        start.assert_called_once()

    def test_it_never_slows_the_request(self):
        release, finished = threading.Event(), threading.Event()

        def slow_job(now=None):
            release.wait(5)
            finished.set()
            return {}

        with mock.patch.object(daily_push, "run_hourly", side_effect=slow_job):
            response = Client().get("/accounts/login/")  # Returns while the job is still waiting.
            self.assertEqual(response.status_code, 200)
            self.assertFalse(finished.is_set())
            release.set()
            self.assertTrue(finished.wait(5))
            for _ in range(100):  # The thread releases the run lock just after.
                if not daily_push._running.locked():
                    break
                threading.Event().wait(0.02)
            self.assertFalse(daily_push._running.locked())

    def test_at_most_once_an_hour(self):
        with mock.patch.object(daily_push, "start_thread") as start:
            for _ in range(3):
                Client().get("/accounts/login/")
        start.assert_called_once()

    def test_never_on_the_internal_triggers(self):
        with mock.patch.object(daily_push, "start_thread") as start:
            Client().post("/internal/purge/")
            Client().post("/internal/daily/")
        start.assert_not_called()

    def test_an_error_never_reaches_the_request(self):
        with mock.patch.object(daily_push, "start_thread", new=Inline()), \
                mock.patch.object(daily_push, "run_hourly", side_effect=RuntimeError("boom")), \
                self.assertLogs("play.daily_push", level="ERROR"):
            response = Client().get("/accounts/login/")
        self.assertEqual(response.status_code, 200)

    def test_it_really_runs_the_job(self):
        with mock.patch.object(daily_push, "start_thread", new=Inline()), \
                mock.patch("django.utils.timezone.now", return_value=lagos(2026, 12, 2, 19, 30)):
            Client().get("/accounts/login/")
        self.assertEqual(sorted(u for u, _ in self.sent), sorted([self.ann.pk, self.ben.pk]))  # The reminders.


class OneAtATimeTests(Setup):
    def test_no_second_run_while_one_is_going(self):
        self.assertTrue(daily_push._running.acquire(blocking=False))
        try:
            with mock.patch.object(daily_push, "start_thread") as start:
                self.assertFalse(daily_push.maybe_run_in_background())
            start.assert_not_called()
            with override_settings(PURGE_TOKEN=TOKEN), mock.patch.object(daily_push, "run_hourly") as run:
                response = Client().post("/internal/daily/", HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
            self.assertEqual(response.json(), {"skipped": "a run is in progress"})
            run.assert_not_called()
        finally:
            daily_push._running.release()

    def test_the_lock_is_released_after_a_run_even_on_error(self):
        with mock.patch.object(daily_push, "start_thread", new=Inline()), \
                mock.patch.object(daily_push, "run_hourly", side_effect=RuntimeError("boom")), \
                self.assertLogs("play.daily_push", level="ERROR"):
            daily_push.maybe_run_in_background()
        self.assertTrue(daily_push._running.acquire(blocking=False))
        daily_push._running.release()


class BothInOneHourTests(Setup):
    """Traffic and the GitHub trigger in the same hour send nothing twice."""

    def test_ready_once(self):
        at = lagos(2026, 12, 2, 19, 30)
        daily_push.run_hourly(now=at)  # Traffic.
        with override_settings(PURGE_TOKEN=TOKEN), mock.patch("django.utils.timezone.now", return_value=at):
            Client().post("/internal/daily/", HTTP_AUTHORIZATION=f"Bearer {TOKEN}")  # GitHub.
        self.assertEqual(len(self.sent), 2)  # One each for Ann and Ben.
        self.assertEqual(DailyPush.objects.filter(kind="ready").count(), 2)

    def test_a_held_turn_once(self):
        night = lagos(2026, 12, 2, 23, 0)
        daily.open_today(self.couple, now=night)
        with self.captureOnCommitCallbacks(execute=True):
            daily.answer(self.ann, self.couple, days.day_of("Africa/Lagos", night), "Hi", now=night)
        self.assertEqual(DailyHeldTurn.objects.count(), 1)
        morning = lagos(2026, 12, 3, 8, 30)
        daily_push.run_hourly(now=morning)
        daily_push.run_hourly(now=morning)
        self.assertEqual([b for u, b in self.sent if u == self.ben.pk].count(
            "Your partner answered the Daily Question. Your turn."), 1)

    def test_a_claimed_held_turn_is_never_sent_by_the_other_run(self):
        night = lagos(2026, 12, 2, 23, 0)
        daily.open_today(self.couple, now=night)
        with self.captureOnCommitCallbacks(execute=True):
            daily.answer(self.ann, self.couple, days.day_of("Africa/Lagos", night), "Hi", now=night)
        held = list(DailyHeldTurn.objects.select_related("user", "day__couple"))
        DailyHeldTurn.objects.all().delete()  # The other run claimed it first.
        with mock.patch.object(DailyHeldTurn.objects, "select_related", return_value=held):
            daily_push.run_hourly(now=lagos(2026, 12, 3, 8, 30))
        self.assertEqual([u for u, _ in self.sent if u == self.ben.pk], [])


class SkippedCountTests(Setup):
    def test_reminders_skipped_as_too_late_are_counted_once(self):
        late = lagos(2026, 12, 2, 22, 30)  # 19:00 + 3 hours has passed.
        first = daily_push.run_hourly(now=late)
        second = daily_push.run_hourly(now=late + datetime.timedelta(minutes=40))
        self.assertEqual(first["ready_skipped_late"], 2)
        self.assertEqual(second["ready_skipped_late"], 0)  # Not counted again.
        self.assertEqual(self.sent, [])

    def test_not_counted_when_nothing_was_waiting(self):
        noon = lagos(2026, 12, 2, 12, 0)
        daily.open_today(self.couple, now=noon)
        for user in (self.ann, self.ben):
            daily.answer(user, self.couple, days.day_of("Africa/Lagos", noon), "Hi", now=noon)
        self.assertEqual(daily_push.run_hourly(now=lagos(2026, 12, 2, 22, 30))["ready_skipped_late"], 0)
