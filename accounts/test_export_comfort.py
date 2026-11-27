"""Download my data and comfort levels (owner, 2026-11-26): it includes your
own comfort setting (never your partner's) and each custom question's
level. Your own custom questions are always included; your partner's (and
those whose author isn't known) only at or below the level you play at, so
a Sweet export leaves out what you chose not to see. Spicy Only's saved
progress is left out too while the couple plays below Spicy."""

import json

from django.test import TestCase

from accounts.export import export_for
from chat.tests import make_couple, with_chat_key
from couples.models import Membership
from game.levels import SPICY, SWEET
from game.models import CustomQuestion
from play import comfort, modes, services


@with_chat_key
class ComfortExportTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.set_levels(SWEET, SWEET)
        for author, level, text in [(self.ann, SPICY, "Ann spicy"), (self.ann, None, "Ann unreviewed"),
                                    (self.ben, SPICY, "Ben spicy"), (self.ben, SWEET, "Ben sweet"),
                                    (self.ben, None, "Ben unreviewed"), (None, None, "Nobody knows"),
                                    (None, SWEET, "Nobody sweet")]:
            CustomQuestion.objects.create(space=self.couple, text=text, mode="questions", author=author, level=level)

    def set_levels(self, ann, ben):
        Membership.objects.filter(user=self.ann).update(comfort=ann)
        Membership.objects.filter(user=self.ben).update(comfort=ben)

    def space(self, user):
        return export_for(user)["couple_spaces"][0]

    def texts(self, user):
        return {q["text"]: q["level"] for q in self.space(user)["custom_questions"]}

    def test_a_sweet_export_has_your_own_questions_and_only_sweet_ones_of_others(self):
        self.assertEqual(self.texts(self.ann), {"Ann spicy": SPICY, "Ann unreviewed": None,
                                                "Ben sweet": SWEET, "Nobody sweet": SWEET})

    def test_at_spicy_everything_is_included(self):
        self.set_levels(SPICY, SPICY)
        self.assertEqual(len(self.texts(self.ann)), 7)

    def test_the_lower_setting_decides_even_for_the_partner_who_chose_spicy(self):
        self.set_levels(SPICY, SWEET)
        self.assertNotIn("Ben spicy", self.texts(self.ann))
        self.assertNotIn("Ann spicy", self.texts(self.ben))
        self.assertIn("Ben spicy", self.texts(self.ben))

    def test_your_own_setting_is_included_never_your_partners(self):
        self.set_levels(SPICY, SWEET)
        space = self.space(self.ann)
        self.assertEqual(space["your_comfort_level"], SPICY)
        self.assertNotIn("partner_comfort_level", json.dumps(space))
        self.assertEqual(self.space(self.ben)["your_comfort_level"], SWEET)

    def test_spicy_only_progress_is_left_out_below_spicy(self):
        self.set_levels(SPICY, SPICY)
        modes.start(self.ann, self.couple, "spicy")
        services.room_for(self.ann, self.couple, "answer_reveal", "spicy")
        rooms = {room["mode"]: room for room in self.space(self.ann)["game_rooms"]}
        self.assertIsNotNone(rooms["spicy"]["state"])
        comfort.set_level(self.ben, self.couple, SWEET)
        rooms = {room["mode"]: room for room in self.space(self.ann)["game_rooms"]}
        self.assertIsNone(rooms["spicy"]["state"])
        self.assertEqual(rooms["spicy"]["status"], "active")  # Still there, kept for later.
