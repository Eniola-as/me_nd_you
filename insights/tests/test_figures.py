"""The Insights figures and charts (docs/INSIGHTS_PLAN.md §2, §5, §6a; CP4):
totals and rates only, for the 30 finished UTC days up to yesterday (12
weeks for weekly figures), "right now" figures from live tables, visit
sources, days filled in by the backfill marked, and server-drawn SVG.
Never a name, email, space id or anything anyone wrote."""

import datetime

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from couples.models import Couple
from insights import figures, jobs
from insights.models import ActivityDay, Counter
from notifications.models import PushSubscription
from play.tests.test_services import make_couple

TODAY = timezone.now().date()


def ago(days):
    return TODAY - datetime.timedelta(days=days)


def put(date, metric, value):
    Counter.objects.update_or_create(date=date, metric=metric, defaults={"value": value})


class FigureTests(TestCase):
    def test_right_now_figures_come_from_live_tables(self):
        couple, (ann, ben) = make_couple("ann@example.com", "ben@example.com")
        friends, (cy,) = make_couple("cy@example.com")
        Couple.objects.filter(pk=friends.pk).update(kind="friends")
        closed, _ = make_couple("dee@example.com")
        Couple.objects.filter(pk=closed.pk).update(closed_at=timezone.now())
        PushSubscription.objects.create(user=ann, endpoint="https://push.example/1", p256dh="k", auth="a")
        PushSubscription.objects.create(user=ann, endpoint="https://push.example/2", p256dh="k", auth="a")
        PushSubscription.objects.create(user=ben, endpoint="https://push.example/3", p256dh="k", auth="a")
        get_user_model().objects.filter(pk=ben.pk).update(daily_push=False)
        now = figures.build()["now"]
        self.assertEqual(now["users"], 4)
        self.assertEqual(now["open_couple_spaces"], 1)
        self.assertEqual(now["open_friends_spaces"], 1)
        self.assertEqual(now["push_devices"], 3)
        self.assertEqual(now["daily_push_people"], 1)  # On, and with a device.

    def test_active_counts_are_live_from_activity_days(self):
        users = [get_user_model().objects.create_user(email=f"u{i}@example.com", password="x-long-passphrase-1")
                 for i in range(3)]
        ActivityDay.objects.create(user=users[0], date=TODAY)
        ActivityDay.objects.create(user=users[1], date=ago(3))
        ActivityDay.objects.create(user=users[0], date=ago(3))
        ActivityDay.objects.create(user=users[2], date=ago(20))
        now = figures.build()["now"]
        self.assertEqual((now["active_today"], now["active_7d"], now["active_30d"]), (1, 2, 3))

    def test_daily_series_cover_the_30_days_up_to_yesterday(self):
        put(ago(1), "users_new", 4)
        put(ago(30), "users_new", 2)
        put(ago(31), "users_new", 99)  # Outside the window.
        put(TODAY, "users_new", 99)  # Not finished.
        series = figures.build()["users_new"]
        self.assertEqual(len(series), 30)
        self.assertEqual((series[0]["date"], series[0]["value"]), (ago(30), 2))
        self.assertEqual((series[-1]["date"], series[-1]["value"]), (ago(1), 4))
        self.assertEqual(sum(p["value"] for p in series), 6)

    def test_page_views_add_both_kinds_and_show_today_so_far(self):
        put(ago(2), "page_views:signed_in", 5)
        put(ago(2), "page_views:signed_out", 7)
        put(TODAY, "page_views:signed_out", 3)
        data = figures.build()
        point = next(p for p in data["page_views"] if p["date"] == ago(2))
        self.assertEqual((point["value"], point["signed_in"], point["signed_out"]), (12, 5, 7))
        self.assertEqual(data["now"]["page_views_today"], 3)

    def test_weekly_spaces_and_invitations(self):
        monday = TODAY - datetime.timedelta(days=TODAY.weekday() + 7)  # Last week's Monday.
        put(monday, "spaces_created:couple", 2)
        put(monday + datetime.timedelta(days=2), "spaces_created:friends", 1)
        put(monday + datetime.timedelta(days=3), "spaces_closed:couple", 1)
        put(monday, "invitations_created", 4)
        put(monday + datetime.timedelta(days=1), "invitations_accepted", 3)
        data = figures.build()
        self.assertEqual(len(data["weeks"]), 12)
        week = next(w for w in data["weeks"] if w["start"] == monday)
        self.assertEqual((week["created_couple"], week["created_friends"], week["closed"]), (2, 1, 1))
        self.assertEqual((week["invitations_created"], week["invitations_accepted"]), (4, 3))
        self.assertEqual(data["acceptance_rate"], 75)

    def test_rounds_per_mode_under_the_names_players_see(self):
        put(ago(1), "rounds:answer_reveal:questions", 3)
        put(ago(2), "rounds:answer_reveal:questions", 2)
        put(ago(2), "rounds:truth_or_dare:truth", 4)
        put(ago(2), "rounds:emoji_decoder:emoji", 1)
        data = figures.build()
        self.assertEqual(data["rounds_by_mode"], [
            {"mode": "Questions", "rounds": 5},
            {"mode": "Truth or Dare", "rounds": 4},
            {"mode": "Emoji Decoder", "rounds": 1},
        ])
        self.assertEqual(sum(p["value"] for p in data["rounds"]), 10)

    def test_two_rooms_of_one_mode_add_up_under_its_name(self):
        put(ago(1), "rounds:answer_reveal:spicy", 3)  # Spicy's private-answers deck.
        put(ago(1), "rounds:questions:spicy", 2)  # A couple's earlier shared Spicy deck.
        self.assertEqual(figures.build()["rounds_by_mode"], [{"mode": "Spicy Only", "rounds": 5}])

    def test_daily_question_rates(self):
        put(ago(1), "daily_opened", 10)
        put(ago(1), "daily_both_answered", 4)
        put(ago(1), "daily_reactions", 6)
        daily = figures.build()["daily"]
        self.assertEqual((daily["opened"], daily["both_answered_rate"], daily["reactions_per_revealed_day"]),
                         (10, 40, 1.5))

    def test_return_rates(self):
        put(ago(1), "cohort_7d", 4)
        put(ago(1), "returned_7d", 1)
        put(ago(2), "cohort_7d", 4)
        put(ago(2), "returned_7d", 3)
        returning = figures.build()["returning"]
        self.assertEqual(returning["rate_7d"], 50)
        self.assertIsNone(returning["rate_30d"])  # Not enough data yet.

    def test_visit_sources_list_every_source(self):
        put(ago(1), "visits_from:tiktok", 8)
        put(ago(2), "visits_from:tiktok", 2)
        put(ago(1), "signups_from:tiktok", 1)
        put(ago(1), "visits_from:other", 3)
        sources = figures.build()["sources"]
        self.assertEqual([s["source"] for s in sources], ["tiktok", "instagram", "whatsapp", "x", "card", "other"])
        tiktok = sources[0]
        self.assertEqual((tiktok["visits"], tiktok["signups"], tiktok["signup_rate"]), (10, 1, 10))
        self.assertIsNone(sources[1]["signup_rate"])

    def test_backfilled_days_are_marked(self):
        put(ago(5), jobs.BACKFILLED, 1)
        put(ago(5), "users_new", 1)
        data = figures.build()
        point = next(p for p in data["users_new"] if p["date"] == ago(5))
        self.assertTrue(point["backfilled"])
        self.assertEqual(data["backfilled_until"], ago(5))


# The CP4 chart and page tests were replaced by the redesign's (test_redesign.py).
