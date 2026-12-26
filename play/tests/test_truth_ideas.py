"""Two Truths' ready-made lines: what's in the list, and who gets which."""

import json
import re

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase

from couples import services
from couples.models import COUPLE, FRIENDS, Membership
from game.emoji import normalise
from play.games.two_truths import MAX_CHARS
from play.truth_ideas import IDEAS, SPICY_IDEAS


class TruthIdeasTests(TestCase):
    def setUp(self):
        cache.clear()

    def lines(self, kind, level, mode="truths"):
        cache.clear()
        n = get_user_model().objects.count()
        a, b = (get_user_model().objects.create_user(email=f"p{n + i}@example.com", password="a-long-passphrase-1") for i in (1, 2))
        space = services.create_space(a, kind)
        services.redeem_invitation(b, services.create_invitation(a, space))
        Membership.objects.filter(couple=space).update(comfort=level, comfort_picked=True)
        client = Client()
        client.force_login(a)
        html = client.get(f"/s/{space.pk}/play/?mode={mode}").content.decode()
        found = re.search(r'<script id="truth-ideas" type="application/json">(.*?)</script>', html, re.S)
        return json.loads(found[1]) if found else None

    def test_every_line_can_be_sent_and_none_is_there_twice(self):
        lines = IDEAS + SPICY_IDEAS
        self.assertGreaterEqual(len(lines), 120)
        self.assertEqual(len({normalise(line) for line in lines}), len(lines))
        for line in lines:
            self.assertLessEqual(len(line), MAX_CHARS)
            self.assertNotRegex(line, r"\s{2}|\.$|—")

    def test_spicy_lines_only_for_a_couple_playing_at_spicy(self):
        self.assertEqual(self.lines(COUPLE, "spicy"), IDEAS + SPICY_IDEAS)
        self.assertEqual(self.lines(COUPLE, "sweet"), IDEAS)
        self.assertEqual(self.lines(FRIENDS, "spicy"), IDEAS)

    def test_only_two_truths_gets_them(self):
        self.assertIsNone(self.lines(COUPLE, "spicy", mode="ayo"))
