"""The Insights redesign (docs/INSIGHTS_PLAN.md §6b; owner's spec, 4 Dec
2026): four pages with a 7/30-day switch, every chart readable on a phone,
and three new figures: the sign-up funnel (with signed-out page views shown
apart, never as a step), time to pair, and opens from the home screen; plus
Emoji Decoder rounds by style. Totals only; the same access rules and the
same "nothing personal" rule on every page."""

import datetime
import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase
from django.utils import timezone

from couples.models import Couple, Membership
from game.models import CustomQuestion
from insights import counting, figures
from insights.models import ActivityDay, Counter, Milestone
from play import services
from play.models import StyleRecord
from play.tests.test_services import make_couple

TODAY = timezone.now().date()
PAGES = ("/insights/numbers/", "/insights/numbers/people/", "/insights/numbers/growth/", "/insights/numbers/play/")
PASSWORD = "a-long-passphrase-1"


def ago(days):
    return TODAY - datetime.timedelta(days=days)


def at(date, hour=12):
    return datetime.datetime.combine(date, datetime.time(hour), tzinfo=datetime.timezone.utc)


def put(date, metric, value):
    Counter.objects.update_or_create(date=date, metric=metric, defaults={"value": value})


def flat(html):
    return " ".join(html.split()).replace("> <", "><")


def operator_client():
    client = Client()
    client.force_login(get_user_model().objects.create_user(
        email="operator-secret@example.com", password=PASSWORD, display_name="OperatorName", is_superuser=True))
    return client


class AccessTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_every_page_is_a_plain_404_for_everyone_but_a_superuser(self):
        member = Client()
        member.force_login(get_user_model().objects.create_user(email="ann@example.com", password=PASSWORD))
        staff = Client(enforce_csrf_checks=True)
        staff.force_login(get_user_model().objects.create_user(email="st@example.com", password=PASSWORD,
                                                               is_staff=True))
        for client in (Client(enforce_csrf_checks=True), member, staff):
            unknown = client.get("/no-such-page-at-all/").content
            for page in PAGES:
                for method in ("get", "post"):
                    with self.subTest(page=page, method=method):
                        response = getattr(client, method)(page)
                        self.assertEqual(response.status_code, 404)
                        self.assertEqual(response.content, unknown)
                response = client.get(page.rstrip("/"))
                self.assertEqual((response.status_code, response.content), (404, unknown))

    def test_a_superuser_sees_every_page_not_indexed_and_not_stored(self):
        client = operator_client()
        for page in PAGES:
            with self.subTest(page=page):
                response = client.get(page)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
                self.assertIn("no-store", response["Cache-Control"])
                self.assertContains(response, '<meta name="robots" content="noindex, nofollow">', html=False)
                self.assertEqual(client.post(page).status_code, 405)

    def test_unknown_insights_addresses_are_plain_404s_even_for_the_operator(self):
        client = operator_client()
        self.assertEqual(client.get("/insights/numbers/people/extra/").status_code, 404)


class LayoutTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = operator_client()

    def test_the_header_switch_tabs_and_footer_on_every_page(self):
        for page in PAGES:
            for query, days in (("", 30), ("?range=7", 7), ("?range=30", 30), ("?range=9", 30), ("?range=x", 30)):
                with self.subTest(page=page, query=query):
                    html = flat(self.client.get(page + query).content.decode())
                    self.assertIn("<h1>Insights</h1>", html)
                    self.assertIn("days in UTC · updated nightly", html)
                    self.assertIn(f'href="{page}?range=7"', html)
                    self.assertIn(f'href="{page}?range=30"', html)
                    for tab in PAGES:
                        self.assertIn(f'href="{tab}?range={days}"', html)  # The tabs keep the range.
                    self.assertEqual(html.count('aria-current="page"'), 1)
                    self.assertIn(f'aria-current="true">{days} days</a>', html)
                    self.assertIn("Totals only. Small numbers can point to a person.", html)

    def test_no_scripts_on_any_page(self):
        for page in PAGES:
            with self.subTest(page=page):
                self.assertNotIn("<script", self.client.get(page).content.decode())

    def test_each_page_has_its_sections(self):
        sections = {
            "/insights/numbers/": ("Right now", "At a glance", "Highlights"),
            "/insights/numbers/people/": ("People", "Coming back", "Visits", "Installed app", "Notifications"),
            "/insights/numbers/growth/": ("From visit to playing", "Where visitors came from", "Invitations", "Spaces"),
            "/insights/numbers/play/": ("Games", "Rounds by game", "Emoji Decoder, by style", "Daily Question"),
        }
        for page, headings in sections.items():
            html = self.client.get(page).content.decode()
            for heading in headings:
                with self.subTest(page=page, heading=heading):
                    self.assertIn(f">{heading}</h2>", html)

    def test_the_daily_charts_follow_the_range(self):
        put(ago(1), "users_new", 3)
        for days in (7, 30):
            html = flat(self.client.get(f"/insights/numbers/people/?range={days}").content.decode())
            chart = html.split("<p>New sign-ups per day</p>")[1].split("</details>")[0]
            with self.subTest(days=days):
                self.assertEqual(chart.count('class="bar"'), days)
                self.assertEqual(chart.count("<tr><td>"), days)
                self.assertIn("Highest 3", chart)
                self.assertIn("Latest 3", chart)

    def test_backfilled_days_stay_marked(self):
        put(ago(3), "totals:backfilled", 1)
        html = flat(self.client.get("/insights/numbers/people/").content.decode())
        self.assertIn("may undercount", html)
        self.assertIn('class="bar backfilled"', html)

    def test_missing_rates_never_show_as_zero_percent(self):
        for page in PAGES:
            with self.subTest(page=page):
                html = self.client.get(page).content.decode()
                self.assertNotIn(">0%<", html)

    def test_nothing_personal_on_any_page(self):
        couple, (ann, ben) = make_couple("ann-private@example.com", "ben-private@example.com")
        get_user_model().objects.filter(pk=ann.pk).update(display_name="AnnPrivateName")
        CustomQuestion.objects.create(space=couple, text="A custom secret question?", mode="truth", kind="truth")
        Membership.objects.filter(user=ann).update(explicit_ok=True)
        ActivityDay.objects.create(user=ann, date=ago(1))
        put(ago(1), "users_new", 2)
        for page in PAGES:
            for days in (7, 30):
                html = self.client.get(f"{page}?range={days}").content.decode()
                for private in ("ann-private", "ben-private", "AnnPrivateName", "A custom secret question",
                                str(couple.pk), "operator-secret", "OperatorName", "xplicit"):
                    with self.subTest(page=page, days=days, private=private):
                        self.assertNotIn(private, html)


class RangeFigureTests(TestCase):
    def test_sums_and_series_cover_the_chosen_days(self):
        put(ago(1), "users_new", 2)
        put(ago(6), "users_new", 1)
        put(ago(8), "users_new", 5)
        put(ago(2), "page_views:signed_in", 4)
        put(ago(2), "page_views:signed_out", 6)
        week, month = figures.build(days=7), figures.build(days=30)
        self.assertEqual((len(week["users_new"]), len(month["users_new"])), (7, 30))
        self.assertEqual((week["totals"]["users_new"], month["totals"]["users_new"]), (3, 8))
        self.assertEqual(week["totals"]["page_views"], 10)
        self.assertEqual(week["users_new"][-1]["label"], f"{ago(1).day} {ago(1):%b}")

    def test_active_people_are_distinct_over_the_range(self):
        user = get_user_model().objects.create_user(email="u@example.com", password=PASSWORD)
        other = get_user_model().objects.create_user(email="o@example.com", password=PASSWORD)
        ActivityDay.objects.create(user=user, date=ago(1))
        ActivityDay.objects.create(user=user, date=ago(2))
        ActivityDay.objects.create(user=other, date=ago(20))
        self.assertEqual(figures.build(days=7)["totals"]["active_people"], 1)
        self.assertEqual(figures.build(days=30)["totals"]["active_people"], 2)

    def test_highlights(self):
        put(ago(1), "visits_from:whatsapp", 9)
        put(ago(1), "visits_from:tiktok", 4)
        put(ago(1), "rounds:truth_or_dare:truth", 12)
        put(ago(1), "rounds:answer_reveal:questions", 3)
        highlights = figures.build()["highlights"]
        self.assertEqual(highlights["top_source"], ("WhatsApp", 9))
        self.assertEqual(highlights["most_played"], ("Truth or Dare", 12))

    def test_no_highlights_without_data(self):
        highlights = figures.build()["highlights"]
        self.assertIsNone(highlights["top_source"])
        self.assertIsNone(highlights["most_played"])

    def test_sources_are_ranked_by_visits(self):
        put(ago(1), "visits_from:x", 2)
        put(ago(1), "visits_from:instagram", 8)
        put(ago(1), "signups_from:instagram", 2)
        ranked = figures.build()["sources_ranked"]
        self.assertEqual([r["name"] for r in ranked], ["Instagram", "X", "TikTok", "WhatsApp", "A shared game", "Other"])
        self.assertEqual((ranked[0]["value"], ranked[0]["note"], ranked[0]["w"]), (8, "· 2 sign-ups · 25%", 100))
        self.assertEqual(ranked[2]["note"], "· 0 sign-ups")  # No visits: no rate.

    def test_invitations_for_the_range_and_paired_weeks(self):
        put(ago(1), "invitations_created", 4)
        put(ago(1), "invitations_accepted", 1)
        put(ago(20), "invitations_created", 6)
        data = figures.build(days=7)
        self.assertEqual(data["invitations"], {"sent": 4, "accepted": 1, "rate": 25})
        self.assertEqual(len(data["weeks"]), 12)
        self.assertTrue(all("label" in w and "h_sent" in w and "h_accepted" in w for w in data["weeks"]))


class FunnelTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.alone = get_user_model().objects.create_user(email="cy@example.com", password=PASSWORD)
        self.old = get_user_model().objects.create_user(email="old@example.com", password=PASSWORD)
        get_user_model().objects.update(date_joined=at(ago(3)))
        get_user_model().objects.filter(pk=self.old.pk).update(date_joined=at(ago(40)))

    def steps(self, days=30):
        return [(s["name"], s["value"], s["note"]) for s in figures.build(days=days)["funnel"]["steps"]]

    def test_signed_out_page_views_are_shown_apart_never_as_a_step(self):
        put(ago(1), "page_views:signed_out", 50)
        funnel = figures.build()["funnel"]
        self.assertEqual(funnel["signed_out_views"], 50)
        self.assertEqual([s["name"] for s in funnel["steps"]],
                         ["Signed up", "Joined a space with someone", "Played a first game"])

    def test_people_new_in_the_range_and_how_far_they_got(self):
        self.assertEqual(self.steps(), [
            ("Signed up", 3, ""),
            ("Joined a space with someone", 2, "· 67% of previous"),
            ("Played a first game", 0, "· 0% of previous"),
        ])
        room = services.room_for(self.ann, self.couple, "questions", "questions")
        services.apply_action(self.ann, room.id, "next", expected_version=room.version, request_id=None)
        self.assertEqual(self.steps()[2], ("Played a first game", 2, "· 100% of previous"))

    def test_a_solved_emoji_puzzle_counts_as_playing(self):
        StyleRecord.objects.create(space=self.couple, game="emoji_decoder", solved=1)
        self.assertEqual(self.steps()[2][1], 2)

    def test_a_space_with_only_one_member_is_not_joining(self):
        couples_alone = Couple.objects.filter(memberships__user=self.alone)
        self.assertFalse(couples_alone.exists())
        self.assertEqual(self.steps()[1][1], 2)

    def test_the_range_picks_who_is_new(self):
        get_user_model().objects.filter(pk=self.alone.pk).update(date_joined=at(ago(10)))
        self.assertEqual(self.steps(days=7)[0], ("Signed up", 2, ""))
        self.assertEqual(self.steps(days=30)[0], ("Signed up", 3, ""))

    def test_nobody_new_means_no_percentages(self):
        get_user_model().objects.update(date_joined=at(ago(60)))
        self.assertEqual(self.steps(), [
            ("Signed up", 0, ""), ("Joined a space with someone", 0, ""), ("Played a first game", 0, ""),
        ])


class PairingTests(TestCase):
    def make(self, email, joined_days_ago):
        user = get_user_model().objects.create_user(email=email, password=PASSWORD)
        get_user_model().objects.filter(pk=user.pk).update(date_joined=at(ago(joined_days_ago), 9))
        user.refresh_from_db()
        return user

    def pair(self, first, second, when):
        from couples import services as couples

        couple = couples.create_couple(first)
        couples.redeem_invitation(second, couples.create_invitation(first, couple))
        Membership.objects.filter(couple=couple, user=first).update(joined_at=first.date_joined)
        Membership.objects.filter(couple=couple, user=second).update(joined_at=when)

    def test_paired_within_7_days_and_the_median(self):
        ann, ben = self.make("ann@example.com", 20), self.make("ben@example.com", 20)
        cy, dee = self.make("cy@example.com", 12), self.make("dee@example.com", 30)
        self.make("eve@example.com", 15)  # Never paired.
        self.pair(ann, ben, at(ago(20), 15))  # 6 hours for both.
        self.pair(cy, dee, at(ago(2)))  # Cy: 10 days later. Dee: 28 days later.
        pairing = figures.build(days=30)["pairing"]
        # Signed up 7 to 37 days ago: ann, ben, cy, dee, eve. Within 7 days: ann, ben.
        self.assertEqual((pairing["people"], pairing["rate"]), (5, 40))
        self.assertEqual(pairing["median"], "5 days")  # Of 0.25, 0.25, 10.1 and 28.1 days: 5.2.

    def test_only_people_who_have_had_7_days(self):
        self.make("new@example.com", 3)
        pairing = figures.build(days=7)["pairing"]
        self.assertEqual((pairing["people"], pairing["rate"], pairing["median"]), (0, None, None))

    def test_a_median_under_a_day(self):
        ann, ben = self.make("ann@example.com", 9), self.make("ben@example.com", 9)
        self.pair(ann, ben, at(ago(9), 10))
        self.assertEqual(figures.build(days=7)["pairing"]["median"], "under a day")

    def test_one_day(self):
        ann, ben = self.make("ann@example.com", 9), self.make("ben@example.com", 9)
        self.pair(ann, ben, at(ago(8), 9))
        self.assertEqual(figures.build(days=7)["pairing"]["median"], "1 day")


class HomeScreenOpenTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_the_installed_app_starts_with_a_marker_and_keeps_its_identity(self):
        manifest = json.loads((Path(settings.BASE_DIR) / "static" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["id"], manifest["start_url"]), ("/", "/?src=pwa"))

    def test_an_open_from_the_home_screen_is_counted_with_no_one_stored(self):
        response = Client().get("/?src=pwa")
        self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)
        client = Client()
        client.force_login(get_user_model().objects.create_user(email="ann@example.com", password=PASSWORD))
        client.get("/?src=pwa")  # Signed in: a redirect to the space page, still an open.
        client.get("/settings/")
        row = Counter.objects.get(metric="opens:home_screen")
        self.assertEqual((row.date, row.value), (TODAY, 2))

    def test_the_page_shows_the_count_the_chart_and_the_iphone_note(self):
        put(ago(1), "opens:home_screen", 5)
        put(ago(9), "opens:home_screen", 4)
        data = figures.build(days=7)
        self.assertEqual(data["installed"]["total"], 5)
        html = flat(operator_client().get("/insights/numbers/people/?range=7").content.decode())
        self.assertIn("Opens from the home screen per day", html)
        since = Milestone.objects.get(key=Milestone.HOME_SCREEN_AND_STYLES).date
        self.assertIn(f"iPhone installs made before {since.day} {since:%b %Y} aren't counted until re-added.", html)
        self.assertNotIn("share", html.lower().split("installed app")[1].split("notifications")[0])


class StyleCounterTests(TestCase):
    def test_a_puzzle_round_counts_under_its_style(self):
        room = type("Room", (), {"game": "emoji_decoder", "variant": "emoji"})()
        counting.count_round(room, "guess", {"phase": "guessing", "style": "team"},
                             {"phase": "round_over", "style": "team"})
        counting.count_round(room, "settle", {"phase": "guessing", "style": "race"},
                             {"phase": "round_over", "style": "race"})
        counting.count_round(room, "next", {"phase": "reveal", "style": "race"}, {"phase": "guessing",
                                                                                   "style": "race"})
        metrics = dict(Counter.objects.values_list("metric", "value"))
        self.assertEqual(metrics, {"rounds:emoji_decoder:emoji": 2, "rounds_style:emoji_decoder:team": 1,
                                   "rounds_style:emoji_decoder:race": 1})

    def test_card_games_have_no_style(self):
        room = type("Room", (), {"game": "answer_reveal", "variant": "questions"})()
        counting.count_round(room, "next", {}, {})
        self.assertFalse(Counter.objects.filter(metric__startswith="rounds_style:").exists())

    def test_the_play_page_ranks_styles_and_says_when_counting_began(self):
        put(ago(1), "rounds_style:emoji_decoder:team", 7)
        put(ago(1), "rounds_style:emoji_decoder:race", 3)
        styles = figures.build()["styles"]
        self.assertEqual([(s["name"], s["value"]) for s in styles], [("Team up", 7), ("Race", 3)])
        html = flat(operator_client().get("/insights/numbers/play/").content.decode())
        since = Milestone.objects.get(key=Milestone.HOME_SCREEN_AND_STYLES).date
        self.assertIn(f"Counted from {since.day} {since:%b %Y}.", html)


class MilestoneTests(TestCase):
    def test_the_deploy_date_is_recorded_once_by_the_migration(self):
        milestone = Milestone.objects.get(key=Milestone.HOME_SCREEN_AND_STYLES)
        self.assertLessEqual(milestone.date, TODAY)
        self.assertEqual({f.name for f in Milestone._meta.get_fields()}, {"id", "key", "date"})
