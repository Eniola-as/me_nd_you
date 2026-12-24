"""Who a rate limit counts, and the limits that don't depend on it
(accounts.limits, owner 2026-12-24)."""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings

from accounts import limits


@override_settings(BEHIND_CLOUDFLARE=True)
class VisitorsAreToldApartTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def sign_in(self, address, email="eve@example.com"):
        return self.client.post("/accounts/login/", {"username": email, "password": "wrong"},
                                HTTP_CF_CONNECTING_IP=address).status_code

    def test_one_busy_visitor_does_not_lock_out_the_next(self):
        statuses = [self.sign_in("203.0.113.7", f"x{n}@example.com") for n in range(21)]
        self.assertEqual((statuses[19], statuses[20]), (200, 429))
        self.assertEqual(self.sign_in("203.0.113.8"), 200)

    def test_a_home_with_many_ipv6_addresses_is_one_visitor(self):
        request = RequestFactory().get("/", HTTP_CF_CONNECTING_IP="2001:db8:1:2:3:4:5:6")
        self.assertEqual(limits.address_of(request), "2001:db8:1:2::")

    def test_nonsense_is_not_an_address(self):
        for value in ("", "unknown", "1.2.3.4, 5.6.7.8", "<script>"):
            self.assertIsNone(limits.address_of(RequestFactory().get("/", HTTP_CF_CONNECTING_IP=value)))

    @override_settings(BEHIND_CLOUDFLARE=False)
    def test_the_header_is_ignored_anywhere_but_render(self):
        self.assertIsNone(limits.address_of(RequestFactory().get("/", HTTP_CF_CONNECTING_IP="203.0.113.7")))

    def test_changing_address_never_gives_more_guesses_at_one_account(self):
        get_user_model().objects.create_user(email="ann@example.com", password="right-horse-9")
        for n in range(limits.ACCOUNT_TRIES):
            self.assertEqual(self.sign_in(f"198.51.100.{n}", "Ann@example.com"), 200)
        response = self.client.post("/accounts/login/", {"username": "ann@example.com", "password": "right-horse-9"},
                                    HTTP_CF_CONNECTING_IP="203.0.113.99")
        self.assertContains(response, "Too many wrong passwords for this account.")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_an_account_that_does_not_exist_gets_the_same_answer(self):
        for n in range(limits.ACCOUNT_TRIES):
            self.sign_in(f"198.51.100.{n}", "nobody@example.com")
        response = self.client.post("/accounts/login/", {"username": "nobody@example.com", "password": "x"},
                                    HTTP_CF_CONNECTING_IP="203.0.113.99")
        self.assertContains(response, "Too many wrong passwords for this account.")

    def test_the_right_password_starts_the_count_again(self):
        get_user_model().objects.create_user(email="ann@example.com", password="right-horse-9")
        for n in range(limits.ACCOUNT_TRIES - 1):
            self.sign_in(f"198.51.100.{n}", "ann@example.com")
        self.client.post("/accounts/login/", {"username": "ann@example.com", "password": "right-horse-9"},
                         HTTP_CF_CONNECTING_IP="203.0.113.99")
        self.assertIn("_auth_user_id", self.client.session)
        self.assertFalse(limits.account_blocked("ann@example.com"))

    def test_everyone_together_has_a_limit_on_password_pages(self):
        statuses = [self.sign_in(f"198.51.{n}.1", f"x{n}@example.com") for n in range(61)]
        self.assertEqual((statuses[59], statuses[60]), (200, 429))

    def test_the_admin_sign_in_has_the_same_limits(self):
        from django.conf import settings

        statuses = [self.client.post(f"/{settings.ADMIN_URL}login/", {"username": f"x{n}@example.com", "password": "x"},
                                     HTTP_CF_CONNECTING_IP="203.0.113.7").status_code for n in range(21)]
        self.assertEqual((statuses[19], statuses[20]), (200, 429))

    def test_someone_signed_in_is_counted_as_themselves(self):
        ann, ben = (get_user_model().objects.create_user(email=f"{n}@example.com", password="x-9-x-9-x") for n in ("a", "b"))
        for person, expected in ((ann, 429), (ben, 302)):
            self.client.force_login(person)
            if person is ann:
                for _ in range(20):
                    self.client.post("/accounts/profile/", {"display_name": "Ann"}, HTTP_CF_CONNECTING_IP="203.0.113.7")
            self.assertEqual(self.client.post("/accounts/profile/", {"display_name": "Ann"},
                                              HTTP_CF_CONNECTING_IP="203.0.113.7").status_code, expected)


class ToldOnceTests(TestCase):
    @override_settings(BEHIND_CLOUDFLARE=True)
    def test_the_log_says_once_whether_visitors_can_be_told_apart_and_no_address(self):
        limits._told["yet"] = False
        with self.assertLogs("accounts.limits", "INFO") as logs:
            for _ in range(2):
                limits.address_of(RequestFactory().get("/", HTTP_CF_CONNECTING_IP="203.0.113.9"))
        self.assertEqual(logs.output, ["INFO:accounts.limits:Rate limits tell visitors apart: yes"])


class LinkColourTests(TestCase):
    def test_a_plain_link_is_never_the_browsers_dark_blue(self):
        self.assertContains(self.client.get("/invite/"), ":where(a) {\n        color: #ff8391;")
