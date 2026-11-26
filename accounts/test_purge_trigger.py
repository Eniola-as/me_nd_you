"""The daily purge trigger: POST /internal/purge/ with the PURGE_TOKEN as a
bearer token runs the purge once (a GitHub Actions schedule calls it, which
also wakes the free Render service). Anything else is refused, attempts are
rate limited, and the token never appears in logs or responses."""

import json
import uuid
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts import deletion
from accounts.checks import check_purge_token
from couples import services as couples
from couples.models import Couple

URL = "/internal/purge/"
TOKEN = "t" * 43  # The length of secrets.token_urlsafe(32).
PROXY_COUNT_UNSET = {"TRUSTED_PROXY_COUNT": None,
                     "REST_FRAMEWORK": {**settings.REST_FRAMEWORK, "NUM_PROXIES": 0}}
ONE_PROXY = {"TRUSTED_PROXY_COUNT": 1, "REST_FRAMEWORK": {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}}


def make_user(email):
    return get_user_model().objects.create_user(email=email, password="a-long-passphrase-1",
                                                display_name=email.split("@")[0].title())


@override_settings(PURGE_TOKEN=TOKEN, **PROXY_COUNT_UNSET)
class PurgeTriggerTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()

    def post(self, token=TOKEN, scheme="Bearer", client=None, **extra):
        headers = {} if token is None else {"HTTP_AUTHORIZATION": f"{scheme} {token}"}
        return (client or self.client).post(URL, **headers, **extra)

    def due_account(self, email="gone@example.com"):
        user = make_user(email)
        get_user_model().objects.filter(pk=user.pk).update(
            is_active=False, deletion_requested_at=timezone.now() - timedelta(days=8))
        return user

    def due_space(self):
        couple = couples.create_couple(make_user(f"{uuid.uuid4().hex[:8]}@example.com"))
        Couple.objects.filter(pk=couple.pk).update(closed_at=timezone.now() - timedelta(days=31))
        return couple

    def exists(self, user):
        return get_user_model().objects.filter(pk=user.pk).exists()

    def test_the_right_token_purges_what_is_due_and_reports_counts_only(self):
        gone, space = self.due_account(), self.due_space()
        kept = make_user("kept@example.com")
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"accounts": 1, "couple_spaces": 1})
        self.assertFalse(self.exists(gone))
        self.assertFalse(Couple.objects.filter(pk=space.pk).exists())
        self.assertTrue(self.exists(kept))
        self.assertNotIn("gone@example.com", response.content.decode())

    def test_missing_wrong_or_malformed_tokens_are_refused_without_purging(self):
        gone = self.due_account()
        for token, scheme in [(None, "Bearer"), ("wrong" + TOKEN[5:], "Bearer"), (TOKEN[:-1], "Bearer"),
                              (TOKEN + "x", "Bearer"), (TOKEN, "Basic"), (TOKEN, "bearer"), ("", "Bearer")]:
            with self.subTest(token=token, scheme=scheme):
                cache.clear()  # Only the token decides here, not the throttle.
                self.assertEqual(self.post(token, scheme).status_code, 404)
        self.assertTrue(self.exists(gone))

    def test_only_post_is_accepted(self):
        gone = self.due_account()
        for method in ("get", "put", "delete"):
            with self.subTest(method=method):
                response = getattr(self.client, method)(URL, HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
                self.assertEqual(response.status_code, 405)
        self.assertTrue(self.exists(gone))

    def test_disabled_without_a_token_or_with_a_short_one(self):
        gone = self.due_account()
        for configured in ("", "short-token", "x" * 31):
            with self.subTest(configured=configured), override_settings(PURGE_TOKEN=configured):
                cache.clear()
                self.assertEqual(self.post(configured).status_code, 404)
                self.assertEqual(self.post("").status_code, 404)
        self.assertTrue(self.exists(gone))

    def test_the_token_is_compared_in_constant_time(self):
        with mock.patch("accounts.views.hmac.compare_digest", return_value=False) as compare:
            self.assertEqual(self.post().status_code, 404)
        compare.assert_called_once_with(TOKEN.encode(), TOKEN.encode())

    def test_the_job_needs_no_csrf_token_and_gets_no_cookies(self):
        response = self.post(client=Client(enforce_csrf_checks=True))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(dict(response.cookies), {})

    def test_a_signed_in_user_without_consents_is_not_redirected(self):
        unconsented = make_user("new@example.com")
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(unconsented)
        self.assertEqual(self.post(client=browser).status_code, 200)

    def test_a_second_run_within_ten_minutes_is_skipped(self):
        self.assertEqual(self.post().json(), {"accounts": 0, "couple_spaces": 0})
        gone = self.due_account()
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"skipped": "ran less than 10 minutes ago"})
        self.assertTrue(self.exists(gone))
        cache.delete("accounts:purge-trigger:last-run")  # As if the 10 minutes had passed.
        self.assertEqual(self.post().json(), {"accounts": 1, "couple_spaces": 0})

    def test_a_failed_purge_answers_500_and_can_be_retried_at_once(self):
        gone = self.due_account()
        broken = Client(raise_request_exception=False)
        with mock.patch("accounts.views.deletion.purge_due", side_effect=RuntimeError("database down")):
            self.assertEqual(self.post(client=broken).status_code, 500)
        self.assertEqual(self.post().json(), {"accounts": 1, "couple_spaces": 0})
        self.assertFalse(self.exists(gone))

    def test_the_hourly_purge_does_not_run_on_this_path(self):
        gone = self.due_account()
        self.post("wrong")
        self.assertTrue(self.exists(gone))  # Any other page would have purged it.
        self.assertTrue(cache.add(deletion.LAST_PURGE_KEY, True, 1))  # Not started either.

    def test_the_token_never_appears_in_logs_or_responses(self):
        with self.assertLogs("accounts", level="INFO") as logs:
            refused = self.post("a-wrong-guess-" + "z" * 30)
            cache.clear()
            accepted = self.post()
        output = "\n".join(logs.output)
        self.assertIn("refused", output)
        for secret in (TOKEN, "a-wrong-guess"):
            self.assertNotIn(secret, output)
            self.assertNotIn(secret, refused.content.decode() + accepted.content.decode())


@override_settings(PURGE_TOKEN=TOKEN)
class PurgeTriggerThrottleTests(TestCase):
    def setUp(self):
        cache.clear()

    def attempt(self, remote="203.0.113.1", forwarded=None, token="wrong"):
        extra = {"REMOTE_ADDR": remote, "HTTP_AUTHORIZATION": f"Bearer {token}"}
        if forwarded:
            extra["HTTP_X_FORWARDED_FOR"] = forwarded
        return Client().post(URL, **extra).status_code

    @override_settings(**PROXY_COUNT_UNSET)
    def test_without_a_trusted_proxy_count_all_clients_share_one_limit(self):
        for n in range(5):
            self.assertEqual(self.attempt(remote=f"203.0.113.{n}", forwarded=f"198.51.100.{n}"), 404)
        self.assertEqual(self.attempt(remote="203.0.113.99", forwarded="198.51.100.99"), 429)
        self.assertEqual(self.attempt(remote="203.0.113.99", token=TOKEN), 429)

    @override_settings(**ONE_PROXY)
    def test_with_a_trusted_proxy_each_real_client_has_its_own_limit(self):
        for _ in range(5):
            self.assertEqual(self.attempt(forwarded="198.51.100.7"), 404)
        self.assertEqual(self.attempt(forwarded="198.51.100.7"), 429)
        # A forged earlier entry doesn't change who the proxy says it is.
        self.assertEqual(self.attempt(forwarded="192.0.2.1, 198.51.100.7"), 429)
        # Another real client is unaffected, and the right token still works for it.
        self.assertEqual(self.attempt(forwarded="198.51.100.8"), 404)
        self.assertEqual(self.attempt(forwarded="198.51.100.8", token=TOKEN), 200)


class PurgeTokenCheckTests(TestCase):
    def ids(self, token):
        with override_settings(PURGE_TOKEN=token):
            return [message.id for message in check_purge_token(None)]

    def test_deploy_check_warns_while_the_trigger_is_disabled_or_weak(self):
        self.assertEqual(self.ids(""), ["accounts.W005"])
        self.assertEqual(self.ids("x" * 31), ["accounts.W006"])
        self.assertEqual(self.ids(TOKEN), [])

    def test_the_check_never_prints_the_token(self):
        with override_settings(PURGE_TOKEN="x" * 31):
            message = check_purge_token(None)[0]
        self.assertNotIn("x" * 31, f"{message.msg} {message.hint}")


class PurgeWorkflowTests(TestCase):
    """.github/workflows/daily-purge.yml, checked as text (no YAML parser is
    installed): least privilege, and the token only ever in an env var."""

    def setUp(self):
        self.text = (Path(settings.BASE_DIR) / ".github" / "workflows" / "daily-purge.yml").read_text()
        self.lines = self.text.splitlines()

    def test_runs_daily_and_on_demand(self):
        self.assertRegex(self.text, r'\n  schedule:\n    - cron: "\d{1,2} \d{1,2} \* \* \*"')
        self.assertIn("\n  workflow_dispatch:", self.text)

    def test_has_no_repository_permissions_and_uses_no_actions(self):
        self.assertIn("\npermissions: {}\n", self.text)
        self.assertEqual([l for l in self.lines if l.strip().startswith(("uses:", "- uses:"))], [])

    def test_the_secret_is_only_read_into_an_env_var(self):
        secret_lines = [l.strip() for l in self.lines if "secrets." in l]
        self.assertEqual(secret_lines, ["PURGE_TOKEN: ${{ secrets.PURGE_TOKEN }}"])
        run = self.text[self.text.index("run: |"):]
        self.assertNotIn("${{", run)  # Expressions in scripts can inject; env vars can't.
        self.assertIn('-H "Authorization: Bearer $PURGE_TOKEN"', run)
        for leak in ("set -x", "echo $PURGE_TOKEN", 'echo "$PURGE_TOKEN"', "--verbose", " -v "):
            self.assertNotIn(leak, run)

    def test_posts_with_retries_and_fails_the_job_on_an_error(self):
        run = self.text[self.text.index("run: |"):]
        for option in ("-X POST", "--fail-with-body", "--retry ", "--retry-all-errors", "--max-time "):
            self.assertIn(option, run)
        self.assertIn("me-nd-you.onrender.com/internal/purge/", self.text)
        self.assertRegex(self.text, r"timeout-minutes: \d+")


class PurgeTriggerConfigTests(TestCase):
    def test_render_takes_the_token_from_the_dashboard(self):
        render_yaml = (Path(settings.BASE_DIR) / "render.yaml").read_text()
        self.assertIn("- key: PURGE_TOKEN\n        sync: false", render_yaml)

    def test_the_response_body_is_plain_counts(self):
        cache.clear()
        with override_settings(PURGE_TOKEN=TOKEN):
            body = Client().post(URL, HTTP_AUTHORIZATION=f"Bearer {TOKEN}").content
        self.assertEqual(set(json.loads(body)), {"accounts", "couple_spaces"})
