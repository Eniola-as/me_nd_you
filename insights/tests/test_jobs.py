"""Nightly totals and retention (docs/INSIGHTS_PLAN.md §4, §6a; CP2): each
finished UTC day's totals are saved as plain numbers, past days are
backfilled once (marked "may undercount"), activity days go after 35 days
(only once their totals are saved) and counters after 2 years; activity
days go at once when an account's deletion is requested, and are in
Download my data. Rounds and Daily reactions are counted as they happen."""

import datetime
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts import deletion
from accounts.export import export_for
from couples.models import Couple, Invitation
from insights import counting, jobs
from insights.models import ActivityDay, Counter
from play import daily, services
from play.models import DailyDay, RoomEvent
from play.tests.test_daily import NOON, Setup as DailySetup
from play.tests.test_services import make_couple

NOW = timezone.now()
TODAY = NOW.date()


def ago(days):
    return TODAY - datetime.timedelta(days=days)


def at(date, hour=12):
    return datetime.datetime.combine(date, datetime.time(hour), tzinfo=datetime.timezone.utc)


def value(metric, date):
    row = Counter.objects.filter(date=date, metric=metric).first()
    return row.value if row else 0


def snapshot():
    return sorted(Counter.objects.values_list("date", "metric", "value"))


class BackfillTests(TestCase):
    """The first run fills in the past from the data still kept."""

    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        get_user_model().objects.update(date_joined=at(ago(20)))
        Couple.objects.filter(pk=self.couple.pk).update(created_at=at(ago(20)), closed_at=at(ago(18)))
        Invitation.objects.update(created_at=at(ago(20)), used_at=at(ago(19)))
        room = services.room_for(self.ann, self.couple, "questions", "questions")
        services.apply_action(self.ann, room.id, "next", expected_version=room.version, request_id=None)
        RoomEvent.objects.filter(kind="next").update(created_at=at(ago(19)))
        Counter.objects.all().delete()  # The live round count; the backfill reads the history.
        day = DailyDay.objects.create(couple=self.couple, date=ago(19))
        DailyDay.objects.filter(pk=day.pk).update(opened_at=at(ago(19)), both_answered_at=at(ago(19), 20))

    def test_past_days_are_filled_in_and_marked(self):
        jobs.run_due(now=NOW)
        self.assertEqual(value("users_new", ago(20)), 2)
        self.assertEqual(value("spaces_created:couple", ago(20)), 1)
        self.assertEqual(value("spaces_closed:couple", ago(18)), 1)
        self.assertEqual(value("invitations_created", ago(20)), 1)
        self.assertEqual(value("invitations_accepted", ago(19)), 1)
        self.assertEqual(value("rounds:questions:questions", ago(19)), 1)
        self.assertEqual(value("daily_opened", ago(19)), 1)
        self.assertEqual(value("daily_both_answered", ago(19)), 1)
        for days in range(1, 21):
            with self.subTest(days=days):
                self.assertEqual(value(jobs.DONE, ago(days)), 1)
                self.assertEqual(value(jobs.BACKFILLED, ago(days)), 1)

    def test_today_is_left_until_it_has_ended(self):
        jobs.run_due(now=NOW)
        self.assertFalse(Counter.objects.filter(date=TODAY, metric=jobs.DONE).exists())

    def test_running_again_changes_nothing(self):
        jobs.run_due(now=NOW)
        before = snapshot()
        jobs.run_due(now=NOW)
        self.assertEqual(snapshot(), before)

    def test_later_days_are_not_marked_as_backfilled(self):
        jobs.run_due(now=NOW)
        jobs.run_due(now=NOW + datetime.timedelta(days=3))
        for date in (TODAY, ago(-1), ago(-2)):
            with self.subTest(date=date):
                self.assertEqual(value(jobs.DONE, date), 1)
                self.assertEqual(value(jobs.BACKFILLED, date), 0)

    def test_live_round_counts_are_never_overwritten_after_the_first_run(self):
        jobs.run_due(now=NOW)
        counting.bump(TODAY, "rounds:questions:questions", 5)
        jobs.run_due(now=NOW + datetime.timedelta(days=1))
        self.assertEqual(value("rounds:questions:questions", TODAY), 5)


class ActivityTotalsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.u1, self.u2, self.u3 = (User.objects.create_user(email=f"u{i}@example.com", password="a-long-passphrase-1")
                                     for i in (1, 2, 3))
        for user, days in ((self.u1, (31, 8, 1)), (self.u2, (3, 1)), (self.u3, (8,))):
            for d in days:
                ActivityDay.objects.create(user=user, date=ago(d))

    def test_active_and_returning_counts_for_a_day(self):
        jobs.run_due(now=NOW)
        day = ago(1)
        self.assertEqual(value("active_1d", day), 2)
        self.assertEqual(value("active_7d", day), 2)
        self.assertEqual(value("active_30d", day), 3)
        self.assertEqual(value("cohort_7d", day), 2)  # u1 and u3, active 7 days before.
        self.assertEqual(value("returned_7d", day), 1)  # u1 came back.
        self.assertEqual(value("cohort_30d", day), 1)
        self.assertEqual(value("returned_30d", day), 1)

    def test_days_with_activity_rows_are_not_backfilled(self):
        jobs.run_due(now=NOW)
        self.assertEqual(value(jobs.BACKFILLED, ago(31)), 0)
        self.assertEqual(value("active_1d", ago(31)), 1)

    def test_missed_days_are_caught_up(self):
        jobs.run_due(now=NOW - datetime.timedelta(days=5))
        jobs.run_due(now=NOW)
        for days in range(1, 6):
            with self.subTest(days=days):
                self.assertEqual(value(jobs.DONE, ago(days)), 1)
        self.assertEqual(value("active_1d", ago(3)), 1)


class RetentionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(email="ann@example.com", password="a-long-passphrase-1")

    def test_activity_days_go_after_35_days_once_counted(self):
        ActivityDay.objects.create(user=self.user, date=ago(36))
        ActivityDay.objects.create(user=self.user, date=ago(35))
        jobs.run_due(now=NOW)
        self.assertEqual(list(ActivityDay.objects.values_list("date", flat=True)), [ago(35)])
        self.assertEqual(value("active_1d", ago(36)), 1)  # Counted before it went.

    def test_counters_go_after_2_years(self):
        Counter.objects.create(date=ago(731), metric="page_views:signed_out", value=3)
        Counter.objects.create(date=ago(730), metric="page_views:signed_out", value=4)
        jobs.run_due(now=NOW)
        self.assertEqual(list(Counter.objects.filter(metric="page_views:signed_out").values_list("value", flat=True)),
                         [4])

    def test_backfill_reaches_back_at_most_2_years(self):
        get_user_model().objects.update(date_joined=at(ago(800)))
        jobs.run_due(now=NOW)
        self.assertFalse(Counter.objects.filter(date__lt=ago(730)).exists())

    def test_asking_to_delete_the_account_deletes_its_activity_days_at_once(self):
        other = get_user_model().objects.create_user(email="ben@example.com", password="a-long-passphrase-1")
        ActivityDay.objects.create(user=self.user, date=ago(1))
        ActivityDay.objects.create(user=other, date=ago(1))
        deletion.request_deletion(self.user)
        self.assertEqual(list(ActivityDay.objects.values_list("user", flat=True)), [other.pk])

    def test_download_my_data_lists_your_activity_days_only(self):
        other = get_user_model().objects.create_user(email="ben@example.com", password="a-long-passphrase-1")
        ActivityDay.objects.create(user=self.user, date=ago(2))
        ActivityDay.objects.create(user=self.user, date=ago(1))
        ActivityDay.objects.create(user=other, date=ago(3))
        self.assertEqual(export_for(self.user)["activity_days"], [ago(2).isoformat(), ago(1).isoformat()])


class TriggerTests(TestCase):
    def test_the_hourly_purge_runs_the_job(self):
        cache.clear()
        with mock.patch("insights.jobs.run_due") as run:
            deletion.maybe_purge()
        run.assert_called_once()

    def test_a_failing_job_never_stops_the_purge(self):
        cache.clear()
        with mock.patch("insights.jobs.run_due", side_effect=RuntimeError), \
                mock.patch("accounts.deletion.purge_due") as purge:
            deletion.maybe_purge()
        purge.assert_called_once()

    @override_settings(PURGE_TOKEN="t" * 43)
    def test_the_daily_purge_trigger_runs_the_job(self):
        cache.clear()
        with mock.patch("insights.jobs.run_due") as run:
            response = Client().post("/internal/purge/", HTTP_AUTHORIZATION="Bearer " + "t" * 43)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"accounts", "couple_spaces"})
        run.assert_called_once()


class LiveRoundTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")

    def act(self, room, action, user=None, payload=None):
        room.refresh_from_db()
        return services.apply_action(user or self.ann, room.id, action, expected_version=room.version,
                                     request_id=None, payload=payload)

    def test_a_card_moving_on_counts_a_round_under_its_game_and_mode(self):
        room = services.room_for(self.ann, self.couple, "questions", "questions")
        self.act(room, "next")
        self.act(room, "next")
        self.act(room, "reset")
        self.assertEqual(value("rounds:questions:questions", timezone.now().date()), 2)

    def test_round_actions_per_game(self):
        self.assertEqual(counting.ROUND_ACTIONS, {
            "questions": "next", "answer_reveal": "next", "pick_reveal": "next", "truth_or_dare": "choose",
            "challenge_turns": "draw", "mixed_turns": "next",
        })

    def test_a_puzzle_round_counts_when_it_ends(self):
        self.assertTrue(counting.is_round("emoji_decoder", "guess", {"phase": "guessing"}, {"phase": "round_over"}))
        self.assertTrue(counting.is_round("emoji_decoder", "settle", {"phase": "guessing"}, {"phase": "round_over"}))
        self.assertFalse(counting.is_round("emoji_decoder", "next", {"phase": "reveal"}, {"phase": "guessing"}))
        self.assertFalse(counting.is_round("emoji_decoder", "ready", {"phase": "round_over"},
                                           {"phase": "round_over"}))


class LiveReactionTests(DailySetup):
    def test_a_new_reaction_is_counted_on_its_day_with_no_one_stored(self):
        self.day()
        self.answer(self.ann, "A")
        self.answer(self.ben, "B")
        daily.react(self.ann, self.couple, NOON.date(), "😍", now=NOON)
        daily.react(self.ann, self.couple, NOON.date(), "😂", now=NOON)  # Changed, not added.
        daily.react(self.ann, self.couple, NOON.date(), "😂", now=NOON)  # Taken back.
        daily.react(self.ben, self.couple, NOON.date(), "😍", now=NOON)
        utc_day = NOON.astimezone(datetime.timezone.utc).date()
        self.assertEqual(list(Counter.objects.values_list("date", "metric", "value")),
                         [(utc_day, "daily_reactions", 2)])
