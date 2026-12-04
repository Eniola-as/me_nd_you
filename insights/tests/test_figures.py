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

from chat.models import ChatMessage
from couples.models import Couple
from game.models import CustomQuestion
from insights import figures, jobs
from insights.models import ActivityDay, Counter
from insights.templatetags.insights_charts import bar_chart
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

    def test_rounds_per_game_and_mode(self):
        put(ago(1), "rounds:questions:questions", 3)
        put(ago(2), "rounds:questions:questions", 2)
        put(ago(2), "rounds:truth_or_dare:spicy", 4)
        data = figures.build()
        self.assertEqual(data["rounds_by_mode"], [
            {"game": "questions", "mode": "questions", "rounds": 5},
            {"game": "truth_or_dare", "mode": "spicy", "rounds": 4},
        ])
        self.assertEqual(sum(p["value"] for p in data["rounds"]), 9)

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
        self.assertEqual([s["source"] for s in sources], ["tiktok", "instagram", "whatsapp", "x", "other"])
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


class ChartTests(TestCase):
    def test_one_bar_per_day_with_its_value_as_a_title(self):
        points = [{"date": ago(2), "value": 3, "backfilled": False}, {"date": ago(1), "value": 0, "backfilled": True}]
        svg = bar_chart(points, "New users")
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn('role="img"', svg)
        self.assertIn('aria-label="New users"', svg)
        self.assertEqual(svg.count("<rect"), 2)
        self.assertIn(f"<title>{ago(2).isoformat()}: 3</title>", svg)
        self.assertIn('class="backfilled"', svg)

    def test_the_latest_value_is_labelled_on_the_chart(self):
        points = [{"date": ago(2), "value": 3, "backfilled": False}, {"date": ago(1), "value": 7, "backfilled": False}]
        svg = bar_chart(points, "New users")
        self.assertRegex(svg, r'<text class="latest"[^>]*>7</text>')

    def test_a_folded_table_gives_every_value_for_phones(self):
        points = [{"date": ago(2), "value": 3, "backfilled": True}, {"date": ago(1), "value": 0, "backfilled": False}]
        html = " ".join(bar_chart(points, "New users").split())
        self.assertIn("<details><summary>See numbers</summary>", html)
        self.assertIn("<tr><th>Date</th><th>Value</th></tr>", html)
        self.assertIn(f"<tr><td>{ago(2).isoformat()} (may undercount)</td><td>3</td></tr>", html)
        self.assertIn(f"<tr><td>{ago(1).isoformat()}</td><td>0</td></tr>", html)
        self.assertNotIn("<details open", html)

    def test_an_empty_chart_still_draws(self):
        svg = bar_chart([{"date": ago(1), "value": 0, "backfilled": False}], "Rounds")
        self.assertIn("<svg", svg)

    def test_labels_are_escaped(self):
        self.assertNotIn("<b>", bar_chart([{"date": ago(1), "value": 1, "backfilled": False}], "<b>"))


class PageTests(TestCase):
    def setUp(self):
        cache.clear()
        self.operator = get_user_model().objects.create_user(
            email="operator-secret@example.com", password="x-long-passphrase-1", display_name="OperatorName",
            is_superuser=True)
        self.client.force_login(self.operator)

    def page(self):
        response = self.client.get("/insights/")
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_an_empty_page_renders(self):
        html = self.page()
        for heading in ("Right now", "Users", "Visits", "Where visitors came from", "Spaces", "Invitations", "Games",
                        "Daily Question", "Returning", "Push"):
            with self.subTest(heading=heading):
                self.assertIn(f">{heading}</h2>", html)
        self.assertIn("Not enough data yet", html)

    def test_it_shows_nothing_personal(self):
        couple, (ann, ben) = make_couple("ann-private@example.com", "ben-private@example.com")
        get_user_model().objects.filter(pk=ann.pk).update(display_name="AnnPrivateName")
        CustomQuestion.objects.create(space=couple, text="A custom secret question?", mode="truth", kind="truth")
        ChatMessage.objects.create(couple=couple, author=ann, body="ciphertext-xyz")
        ActivityDay.objects.create(user=ann, date=ago(1))
        jobs.run_due()
        html = self.page()
        for private in ("ann-private", "ben-private", "AnnPrivateName", "A custom secret question", "ciphertext-xyz",
                        str(couple.pk), "operator-secret", "OperatorName"):
            with self.subTest(private=private):
                self.assertNotIn(private, html)

    def test_charts_are_inline_svg_without_scripts_or_libraries(self):
        put(ago(1), "users_new", 2)
        html = self.page()
        self.assertIn("<svg", html)
        main = html[html.index("<h1>Insights</h1>"):html.index("</main>")]  # The base page's own scripts follow.
        self.assertNotIn("<script", main)
        self.assertEqual(main.count("<svg"), 4)
        self.assertEqual(main.count("<summary>See numbers</summary>"), 4)  # One per chart.

    def test_the_sources_table_and_the_backfill_note(self):
        put(ago(3), "visits_from:whatsapp", 6)
        put(ago(3), "signups_from:whatsapp", 3)
        put(ago(4), jobs.BACKFILLED, 1)
        html = " ".join(self.page().split())
        self.assertIn("<td>whatsapp</td><td>6</td><td>3</td><td>50%</td>", html.replace("> <", "><"))
        self.assertIn(f"may undercount", html)
        self.assertIn(ago(4).isoformat(), html)
