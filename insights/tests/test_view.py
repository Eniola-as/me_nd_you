"""The /insights/ page (docs/INSIGHTS_PLAN.md §1; CP3): only a signed-in
superuser sees it. Everyone else gets exactly what an unknown address
gives, whatever the method or spelling, so the page's existence isn't
revealed. Not indexed, not cached, read-only, not in the service worker."""

from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase

from insights.models import ActivityDay, Counter

PASSWORD = "a-long-passphrase-1"


def make_user(email, **flags):
    return get_user_model().objects.create_user(email=email, password=PASSWORD, display_name="Ann", **flags)


class WhoSeesItTests(TestCase):
    def setUp(self):
        cache.clear()

    def unknown(self, client, method="get", path="/no-such-page-at-all/"):
        return getattr(client, method)(path)

    def assert_like_an_unknown_address(self, client, method="get", path="/insights/"):
        response = getattr(client, method)(path)
        expected = self.unknown(client, method)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.content, expected.content)
        self.assertNotIn("Location", response)

    def test_signed_out_visitors_get_a_plain_404_not_a_sign_in_redirect(self):
        self.assert_like_an_unknown_address(Client())

    def test_ordinary_members_get_the_same_404(self):
        client = Client()
        client.force_login(make_user("ann@example.com"))
        self.assert_like_an_unknown_address(client)

    def test_staff_who_arent_superusers_get_the_same_404(self):
        client = Client()
        client.force_login(make_user("st@example.com", is_staff=True))
        self.assert_like_an_unknown_address(client)

    def test_other_methods_and_spellings_give_nothing_away(self):
        client = Client(enforce_csrf_checks=True)
        for method in ("post", "put", "delete", "head"):
            with self.subTest(method=method):
                self.assert_like_an_unknown_address(client, method)
        response = client.get("/insights")  # No redirect to the slash form.
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.content, self.unknown(client).content)

    def test_a_superuser_sees_the_page(self):
        client = Client()
        client.force_login(make_user("op@example.com", is_superuser=True))
        response = client.get("/insights/numbers/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>Insights</h1>", html=False)
        self.assertEqual(client.get("/insights").status_code, 301)

    def test_the_superuser_page_is_read_only(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(make_user("op@example.com", is_superuser=True))
        self.assertEqual(client.post("/insights/numbers/").status_code, 405)
        self.assertNotContains(client.get("/insights/numbers/"), "<form")


class HeadersTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client.force_login(make_user("op@example.com", is_superuser=True))
        self.response = self.client.get("/insights/numbers/")

    def test_not_indexed(self):
        self.assertContains(self.response, '<meta name="robots" content="noindex, nofollow">', html=False)
        self.assertEqual(self.response["X-Robots-Tag"], "noindex, nofollow")

    def test_never_stored(self):
        self.assertIn("no-store", self.response["Cache-Control"])

    def test_viewing_it_is_not_counted(self):
        self.assertFalse(Counter.objects.filter(metric__startswith="page_views:").exists())
        self.assertFalse(ActivityDay.objects.exists())


class NotListedTests(TestCase):
    def test_not_in_the_service_worker(self):
        worker = (Path(settings.BASE_DIR) / "static" / "service-worker.js").read_text(encoding="utf-8")
        self.assertNotIn("insights", worker)

    def test_not_in_the_admin(self):
        from django.contrib import admin

        self.assertFalse(any(model._meta.app_label == "insights" for model in admin.site._registry))

    def test_not_linked_from_any_template(self):
        for path in Path(settings.BASE_DIR).glob("*/templates/**/*.html"):
            if path.parts[-3:-1] == ("insights", "templates") or "insights" in path.parts[-2:]:
                continue
            with self.subTest(template=str(path)):
                self.assertNotIn("/insights", path.read_text(encoding="utf-8"))
