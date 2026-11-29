"""Database reset notice (owner, 2026-11-29): the dialog is only for
browsers the pre-reset app left something in, and a failed sign-in says the
beta database was reset."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

PASSWORD = "a-long-passphrase-1"
HINT = "Had a beta account? We reset the beta database, so please create a new account."
STALE = 'data-old-session="1"'
FRESH = 'data-old-session="0"'


def with_old_session_cookie():
    client = Client()
    client.cookies[settings.SESSION_COOKIE_NAME] = "a-session-from-the-old-database"
    return client


@override_settings(DATABASE_RESET_NOTICE=True)
class ResetDialogTests(TestCase):
    def test_pages_carry_the_dialog_and_its_script(self):
        for path in ["/", "/accounts/login/", "/accounts/register/", "/privacy/"]:
            with self.subTest(path):
                page = Client().get(path)
                self.assertContains(page, 'id="database-reset-dialog"')
                self.assertContains(page, "js/reset-notice.js")

    def test_a_brand_new_visitor_is_not_marked_as_returning(self):
        for path in ["/", "/accounts/login/"]:
            with self.subTest(path):
                page = Client().get(path)
                self.assertContains(page, FRESH)
                self.assertNotContains(page, STALE)

    def test_a_session_cookie_from_the_old_database_marks_a_returning_browser(self):
        for path in ["/", "/accounts/login/"]:
            with self.subTest(path):
                self.assertContains(with_old_session_cookie().get(path), STALE)

    def test_a_current_session_is_not_an_old_one(self):
        user = get_user_model().objects.create_user(email="ann@example.com", password=PASSWORD)
        client = Client()
        client.force_login(user)
        self.assertContains(client.get("/privacy/"), FRESH)

    @override_settings(DATABASE_RESET_NOTICE=False)
    def test_switched_off_there_is_no_dialog(self):
        page = with_old_session_cookie().get("/")
        self.assertNotContains(page, 'id="database-reset-dialog"')
        self.assertNotContains(page, "js/reset-notice.js")


@override_settings(DATABASE_RESET_NOTICE=True)
class FailedSignInHintTests(TestCase):
    def setUp(self):
        get_user_model().objects.create_user(email="ann@example.com", password=PASSWORD)

    def post(self, email, password):
        return Client().post("/accounts/login/", {"username": email, "password": password})

    def test_a_wrong_password_or_unknown_email_shows_the_hint(self):
        for email, password in [("ann@example.com", "wrong-password-1"), ("old@example.com", PASSWORD)]:
            with self.subTest(email):
                self.assertContains(self.post(email, password), HINT)

    def test_no_hint_before_trying_or_for_a_blank_form(self):
        self.assertNotContains(Client().get("/accounts/login/"), HINT)
        self.assertNotContains(self.post("", ""), HINT)

    def test_signing_in_works_as_before(self):
        response = self.post("ann@example.com", PASSWORD)
        self.assertEqual(response.status_code, 302)

    @override_settings(DATABASE_RESET_NOTICE=False)
    def test_switched_off_there_is_no_hint(self):
        self.assertNotContains(self.post("ann@example.com", "wrong-password-1"), HINT)
