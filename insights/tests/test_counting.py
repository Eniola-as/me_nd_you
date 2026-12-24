"""Usage counting (docs/INSIGHTS_PLAN.md §3, CP1): dated counters with no
personal data, one (user, date) row per active day, and visit sources from
?ref= links, carried to sign-up without any cookie or session."""

import datetime
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse
from django.test import RequestFactory, TestCase
from django.utils import timezone

from accounts.testing import without_auto_consent
from insights.middleware import UsageCountingMiddleware
from insights.models import ActivityDay, Counter

PASSWORD = "a-long-passphrase-1"
TICKED = {box: "on" for box in ["confirm_age", "agree_terms", "agree_sensitive", "agree_transfer"]}


def count(metric, date=None):
    row = Counter.objects.filter(date=date or timezone.now().date(), metric=metric).first()
    return row.value if row else 0


def make_user(email="ann@example.com"):
    return get_user_model().objects.create_user(email=email, password=PASSWORD, display_name="Ann")


class StoredShapeTests(TestCase):
    def test_a_counter_holds_only_a_date_a_metric_and_a_number(self):
        self.assertEqual({f.name for f in Counter._meta.get_fields()}, {"id", "date", "metric", "value"})

    def test_an_activity_day_holds_only_a_person_and_a_date(self):
        self.assertEqual({f.name for f in ActivityDay._meta.get_fields()}, {"id", "user", "date"})

    def test_activity_days_go_with_the_account(self):
        user = make_user()
        ActivityDay.objects.create(user=user, date=timezone.now().date())
        user.delete()
        self.assertFalse(ActivityDay.objects.exists())


class PageViewTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_a_signed_out_page_load_is_counted(self):
        self.client.get("/")
        self.client.get("/privacy/")
        self.assertEqual(count("page_views:signed_out"), 2)
        self.assertEqual(count("page_views:signed_in"), 0)

    def test_a_signed_in_page_load_is_counted_apart(self):
        self.client.force_login(make_user())
        self.assertEqual(self.client.get("/settings/").status_code, 200)
        self.assertEqual(count("page_views:signed_in"), 1)
        self.assertEqual(count("page_views:signed_out"), 0)

    def test_what_isnt_a_page_load_is_not_counted(self):
        self.client.get("/service-worker.js")  # Not HTML.
        self.client.get("/offline/")  # Fetched by the service worker.
        self.client.get("/" + settings.ADMIN_URL + "login/")
        self.client.get("/no-such-page/")  # 404.
        self.client.post("/privacy/")  # Not a GET.
        self.client.force_login(make_user())
        self.client.get("/")  # A redirect to the space page.
        self.assertFalse(Counter.objects.filter(metric__startswith="page_views:").exists())

    def test_api_internal_insights_and_socket_paths_are_never_counted(self):
        middleware = UsageCountingMiddleware(lambda request: HttpResponse("<p>hi</p>"))
        factory = RequestFactory()
        for path in ("/api/s/x/state/", "/internal/purge/", "/insights/", "/ws/s/x/"):
            request = factory.get(path)
            request.user = mock.Mock(is_authenticated=False)
            middleware(request)
        self.assertFalse(Counter.objects.exists())

    def test_counting_a_signed_out_visit_creates_no_session_or_cookie(self):
        response = self.client.get("/?ref=tiktok")
        self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)
        self.assertFalse(Session.objects.exists())
        self.assertEqual(count("page_views:signed_out"), 1)

    def test_days_are_counted_apart(self):
        later = timezone.now() + datetime.timedelta(days=1)
        self.client.get("/")
        with mock.patch("insights.middleware.timezone.now", return_value=later):
            self.client.get("/")
        self.assertEqual(count("page_views:signed_out"), 1)
        self.assertEqual(count("page_views:signed_out", later.date()), 1)


class ActivityDayTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_one_row_per_person_per_day(self):
        user = make_user()
        self.client.force_login(user)
        self.client.get("/settings/")
        self.client.get("/settings/")
        self.client.get("/privacy/")
        self.assertEqual(list(ActivityDay.objects.values_list("user", "date")), [(user.pk, timezone.now().date())])

    def test_a_new_day_adds_a_row(self):
        user = make_user()
        self.client.force_login(user)
        self.client.get("/settings/")
        with mock.patch("insights.middleware.timezone.now", return_value=timezone.now() + datetime.timedelta(days=1)):
            self.client.get("/settings/")
        self.assertEqual(ActivityDay.objects.filter(user=user).count(), 2)

    def test_using_the_app_without_loading_a_page_counts_too(self):
        user = make_user()
        self.client.force_login(user)
        self.client.get("/settings/")  # Records the consent check in the session.
        ActivityDay.objects.all().delete()
        session = self.client.session
        session.pop("insights:active_on", None)
        session.save()
        response = self.client.post("/accounts/time-zone/", {"zone": "Europe/Berlin"})
        self.assertLess(response.status_code, 400)
        self.assertTrue(ActivityDay.objects.filter(user=user).exists())

    def test_nobody_is_counted_before_consenting_to_the_current_policy(self):
        with without_auto_consent():
            user = make_user()
        self.client.force_login(user)
        self.client.get("/settings/")  # Sent to the consent page.
        self.client.get("/privacy/")  # Open before consenting.
        self.client.get("/accounts/consent/")
        self.assertFalse(ActivityDay.objects.exists())

    def test_signed_out_visitors_have_no_activity_rows(self):
        self.client.get("/")
        self.assertFalse(ActivityDay.objects.exists())


class VisitSourceTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_a_ref_link_counts_a_visit_under_its_source(self):
        for ref in ("tiktok", "TikTok", "instagram", "whatsapp", "x"):
            self.client.get(f"/?ref={ref}")
        self.assertEqual(count("visits_from:tiktok"), 2)
        self.assertEqual(count("visits_from:instagram"), 1)
        self.assertEqual(count("visits_from:whatsapp"), 1)
        self.assertEqual(count("visits_from:x"), 1)

    def test_any_other_value_counts_as_other(self):
        for ref in ("facebook", "", "<script>", "x" * 500):
            self.client.get("/", {"ref": ref})
        self.assertEqual(count("visits_from:other"), 4)
        # (How long pages took is written in batches, so it may be there too.)
        self.assertEqual(set(Counter.objects.exclude(metric__startswith="page_ms:").values_list("metric", flat=True)),
                         {"visits_from:other", "page_views:signed_out", "door:landing"})

    def test_a_signed_in_ref_visit_counts_though_it_redirects(self):
        self.client.force_login(make_user())
        self.client.get("/?ref=whatsapp")
        self.assertEqual(count("visits_from:whatsapp"), 1)

    def test_the_landing_page_carries_the_source_to_sign_up_and_sign_in(self):
        response = self.client.get("/?ref=tiktok")
        # Play first, sign up after (couples.starter): the picks carry it on.
        self.assertContains(response, 'href="/start/?from=tiktok"')
        self.assertContains(self.client.get("/start/?from=tiktok"), '<input type="hidden" name="from" value="tiktok"', html=False)
        done = self.client.post("/start/", {"who": "couple", "q0": "a", "q1": "a", "q2": "b", "from": "tiktok"})
        self.assertRedirects(done, "/accounts/register/?from=tiktok", fetch_redirect_response=False)
        self.assertContains(response, 'href="/accounts/login/?from=tiktok"')

    def test_carried_links_are_not_counted_as_new_visits(self):
        self.client.get("/?ref=tiktok")
        self.client.get("/accounts/login/?from=tiktok")
        response = self.client.get("/accounts/register/?from=tiktok")
        self.assertEqual(count("visits_from:tiktok"), 1)
        self.assertContains(response, '<input type="hidden" name="from" value="tiktok"', html=False)

    def test_sign_in_carries_it_on_to_sign_up(self):
        response = self.client.get("/accounts/login/?from=instagram")
        self.assertContains(response, 'href="/start/?from=instagram"')

    def test_a_ref_link_straight_to_sign_up_counts_and_carries(self):
        response = self.client.get("/accounts/register/?ref=x")
        self.assertEqual(count("visits_from:x"), 1)
        self.assertContains(response, 'name="from" value="x"')

    def test_carried_values_are_cleaned_too(self):
        response = self.client.get("/accounts/register/", {"from": '"><script>'})
        self.assertContains(response, 'name="from" value="other"')
        self.assertNotContains(response, '"><script>')

    def test_no_source_means_plain_links(self):
        response = self.client.get("/")
        self.assertContains(response, 'href="/accounts/register/"')
        self.assertNotContains(response, 'name="from"')

    def register(self, **extra):
        return self.client.post("/accounts/register/", {
            "display_name": "Eve", "email": "eve@example.com", "password1": PASSWORD, "password2": PASSWORD,
            **TICKED, **extra,
        })

    def test_a_sign_up_is_counted_under_the_carried_source(self):
        response = self.register(**{"from": "tiktok"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(count("signups_from:tiktok"), 1)

    def test_an_unknown_carried_source_signs_up_as_other(self):
        self.register(**{"from": "myspace"})
        self.assertEqual(count("signups_from:other"), 1)

    def test_a_sign_up_without_a_source_adds_no_source_count(self):
        self.register()
        self.assertFalse(Counter.objects.filter(metric__startswith="signups_from:").exists())

    def test_a_failed_sign_up_is_not_counted(self):
        response = self.register(**{"from": "tiktok", "password2": "something-else-1"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Counter.objects.filter(metric__startswith="signups_from:").exists())
        self.assertContains(response, 'name="from" value="tiktok"')

    def test_the_source_is_never_stored_with_the_account(self):
        self.register(**{"from": "tiktok"})
        user = get_user_model().objects.get(email="eve@example.com")
        values = [str(getattr(user, f.attname)) for f in user._meta.concrete_fields]
        self.assertNotIn("tiktok", " ".join(values))
