"""Tap feedback on every page (owner, 2026-11-27): a press-in on buttons,
button-styled links, mode tiles and the card, which only darkens with
"reduce motion" (the card's flip is left as it is); a short vibration on
phones that support it (static/js/feedback.js), with a per-device
Vibration switch in Settings, on by default."""

import re
from pathlib import Path

from django.conf import settings
from django.test import Client, TestCase

from accounts.consents import CONSENT_KINDS, record_consents
from chat.tests import make_couple

PUBLIC_PAGES = ["/", "/accounts/login/", "/accounts/register/", "/privacy/"]
MEMBER_PAGES = ["/space/", "/settings/", "/modes/", "/play/?mode=questions", "/answers/"]


class FeedbackPageTests(TestCase):
    def setUp(self):
        space, (ann, _ben) = make_couple("ann@example.com", "ben@example.com")
        record_consents(ann, CONSENT_KINDS)
        self.member = Client()
        self.member.force_login(ann)
        from play import modes
        from unittest import mock
        with mock.patch("play.modes.notify"):
            modes.start(ann, space, "questions")

    def html(self, page):
        client = self.member if page in MEMBER_PAGES else Client()
        return client.get(page, follow=True).content.decode()  # On to the space's own page.

    def test_every_page_has_the_press_effect_and_the_vibration_script_once(self):
        for page in PUBLIC_PAGES + MEMBER_PAGES:
            with self.subTest(page):
                html = self.html(page)
                self.assertEqual(len(re.findall(r'<script src="[^"]*js/feedback[^"]*"></script>', html)), 1)
                self.assertIn("transform: scale(0.97)", html)

    def test_the_script_loads_before_the_page_uses_it(self):
        html = self.html("/play/?mode=questions")
        self.assertNotRegex(html, r'js/feedback[^"]*" defer')
        self.assertLess(html.index("js/feedback"), html.index("window.meYouFeedback"))

    def test_reduce_motion_only_stops_the_press_movement(self):
        style = (Path(settings.BASE_DIR) / "accounts" / "templates" / "accounts" / "_press.html").read_text(
            encoding="utf-8")
        reduced = style[style.index("prefers-reduced-motion"):]
        self.assertIn("transform: none", reduced)
        self.assertNotIn("flipper", style)  # The flip itself is untouched.
        self.assertNotIn("filter", reduced)  # Still darkens.

    def test_the_offline_page_stays_self_contained(self):
        self.assertNotIn("js/feedback", Client().get("/offline/").content.decode())

    def test_settings_has_the_vibration_switch_for_this_device(self):
        html = self.html("/settings/")
        self.assertIn('id="vibration-toggle"', html)
        self.assertIn("this device", html)
        self.assertIn("meYouFeedback.setOn", html)
        self.assertIn("iPhones", html)

    def test_the_play_page_pulses_at_the_key_moments(self):
        html = self.html("/play/?mode=questions")
        for moment in ('keyMoment(`answers:', 'keyMoment(`picks:', 'keyMoment(`done:'):
            self.assertIn(moment, html)
