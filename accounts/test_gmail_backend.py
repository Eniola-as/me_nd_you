"""Account emails through the owner's Gmail (tools/gmail_sender.gs). The
script's own side is in tests/js/gmail-sender.test.js."""

import hashlib
import hmac
import json
import shutil
import subprocess
from unittest import mock, skipUnless

import requests
from django.conf import settings
from django.core.checks import run_checks
from django.core.mail import EmailMessage
from django.test import SimpleTestCase, override_settings

from accounts import emails
from accounts.gmail_backend import GmailSendError, valid_script_url
from accounts.models import User
from game.tests.utils import load_settings

URL = "https://script.google.com/macros/s/AKfy-1_x/exec"
REPLY_AT = "https://script.googleusercontent.com/macros/echo?user_content_key=abc"
GMAIL = dict(EMAIL_PROVIDER="gmail", EMAIL_SCRIPT_URL=URL, EMAIL_API_KEY="the-key",
             EMAIL_BACKEND="accounts.gmail_backend.EmailBackend", PRIVACY_CONTACT_EMAIL="me@example.com")


def answer(status=200, body=None, location=None):
    response = requests.Response()
    response.status_code = status
    response._content = body if isinstance(body, bytes) else json.dumps(body).encode()
    if location:
        response.headers["Location"] = location
    return response


@override_settings(**GMAIL)
class GmailBackendTests(SimpleTestCase):
    def send(self, reply=None, first=None, template="password_reset"):
        self.post = mock.patch("accounts.gmail_backend.requests.post",
                               return_value=first or answer(302, b"", REPLY_AT)).start()
        self.get = mock.patch("accounts.gmail_backend.requests.get",
                              return_value=answer(body={"ok": True}) if reply is None else reply).start()
        self.addCleanup(mock.patch.stopall)
        emails.send_account_email(User(email="ann@example.com"), template, {"link": "https://x.test/#a.b"})

    def sent(self):
        body = json.loads(self.post.call_args.kwargs["data"])
        return body, json.loads(body["message"])

    def test_it_posts_a_signed_message_and_reads_the_reply_where_google_points(self):
        self.send()
        self.assertEqual(self.post.call_args.args, (URL,))
        self.assertEqual(self.get.call_args.args, (REPLY_AT,))
        body, message = self.sent()
        self.assertEqual(body["signature"], hmac.new(b"the-key", body["message"].encode(), hashlib.sha256).hexdigest())
        self.assertEqual((message["to"], message["replyTo"]), ("ann@example.com", "me@example.com"))
        self.assertIn("https://x.test/#a.b", message["text"])
        self.assertIn("https://x.test/#a.b", message["html"])
        self.assertNotIn("the-key", self.post.call_args.kwargs["data"])

    def test_only_resets_and_deletions_may_use_the_last_of_the_day(self):
        self.send()
        self.assertTrue(self.sent()[1]["urgent"])
        self.send(template="verify")
        self.assertFalse(self.sent()[1]["urgent"])

    def test_every_email_has_its_own_id(self):
        self.send()
        first = self.sent()[1]["id"]
        self.send()
        self.assertNotEqual(first, self.sent()[1]["id"])

    def test_a_refusal_says_why_in_one_word_and_never_the_message(self):
        for reply, why in [(answer(body={"ok": False, "error": "daily_limit"}), "daily_limit"),
                           (answer(body={"ok": False, "error": "see https://x.test"}), "failed"),
                           (answer(body=[1]), "failed"),
                           (answer(body=b"<html>Sorry, unable to open the file</html>"), "not_the_script"),
                           (answer(500, b""), "http_500")]:
            with self.subTest(why), self.assertRaises(GmailSendError) as caught:
                self.send(reply=reply)
            self.assertEqual(str(caught.exception), why)

    def test_the_reply_is_never_fetched_from_anywhere_else(self):
        for place in ["https://evil.test/", "http://script.googleusercontent.com/x",
                      "https://script.googleusercontent.com.evil.test/", "https://accounts.google.com/signin"]:
            with self.subTest(place), self.assertRaisesMessage(GmailSendError, "unexpected_redirect"):
                self.send(first=answer(302, b"", place))
            self.get.assert_not_called()
            mock.patch.stopall()

    def test_a_lost_connection_never_puts_the_address_in_the_log(self):
        with mock.patch("accounts.gmail_backend.requests.post", side_effect=requests.ConnectionError(URL)), \
                self.assertRaises(GmailSendError) as caught:
            emails.send_account_email(User(email="ann@example.com"), "password_reset", {"link": "x"})
        self.assertEqual(str(caught.exception), "ConnectionError")
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)

    def test_a_page_never_waits_for_an_email_nobody_is_waiting_on(self):
        with mock.patch("accounts.emails.threading.Thread") as thread:
            emails.send_soon(User(email="ann@example.com"), "account_deletion", {})
        thread.return_value.start.assert_called_once()

    def test_one_request_for_each_person(self):
        with mock.patch("accounts.gmail_backend._call") as call:
            EmailMessage("Hi", "Body", None, ["a@example.com", "b@example.com"]).send()
        self.assertEqual(call.call_count, 2)


class GmailSettingsTests(SimpleTestCase):
    def test_gmail_is_a_provider_with_no_smtp(self):
        values = load_settings({"EMAIL_PROVIDER": "gmail", "EMAIL_API_KEY": "k", "EMAIL_SCRIPT_URL": f" {URL} "},
                               ["EMAIL_BACKEND", "EMAIL_ENABLED", "EMAIL_SCRIPT_URL", "ANYMAIL"])
        self.assertEqual(values, {"EMAIL_BACKEND": "accounts.gmail_backend.EmailBackend", "EMAIL_ENABLED": True,
                                  "EMAIL_SCRIPT_URL": URL, "ANYMAIL": {}})

    def test_only_a_web_app_address_will_do(self):
        self.assertTrue(valid_script_url(URL))
        for bad in ["", URL.replace("https", "http"), URL.replace("/exec", "/dev"), "https://evil.test/macros/s/x/exec",
                    "https://script.google.com.evil.test/macros/s/x/exec"]:
            self.assertFalse(valid_script_url(bad), bad)

    def test_a_missing_address_is_warned_about(self):
        def ids():
            return [w.id for w in run_checks(include_deployment_checks=True)]
        with override_settings(**{**GMAIL, "EMAIL_SCRIPT_URL": ""}):
            self.assertIn("accounts.W007", ids())
        with override_settings(**GMAIL):
            self.assertNotIn("accounts.W007", ids())


@skipUnless(shutil.which("node"), "Node isn't installed")
class SameSignatureTests(SimpleTestCase):
    def test_the_script_and_the_app_sign_alike(self):
        """Runs the script itself in Node with what the app really sends."""
        with override_settings(**GMAIL), mock.patch("accounts.gmail_backend._call") as call:
            EmailMessage("Hé & ẹ̀yin", "Ẹ káàárọ̀ ❤️", None, ["ann@example.com"]).send()
        result = subprocess.run(["node", "tests/js/gmail-sender-run.js", "the-key"], input=call.call_args.args[0],
                                cwd=settings.BASE_DIR, capture_output=True, encoding="utf-8", check=True)
        reply = json.loads(result.stdout)
        self.assertEqual(reply["answer"], {"ok": True})
        self.assertEqual(reply["sent"][0]["body"], "Ẹ káàárọ̀ ❤️")
        self.assertEqual(reply["sent"][0]["name"], "Me & You")
