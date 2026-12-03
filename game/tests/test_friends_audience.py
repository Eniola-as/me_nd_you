"""Spaces checkpoint 7 (owner, 2026-11-27): what friends spaces get.

The owner's classification of the 1,738 Sweet bank questions
(game/data/friends_audience.tsv: 1,404 friends_ok, 334 couple_only) is in
every database (migration 0014); every Spicy question is couples only. A
friends space gets only friends_ok questions and its own, in every mode
(enforced in play/cards.py), plays at Sweet, and never has Spicy Only."""

import csv
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import TestCase

from couples import services as couples
from couples.models import FRIENDS
from couples.test_space_isolation import make_user, signed_in
from game.audience import COUPLE_ONLY, FOR_FRIENDS, FRIENDS_OK
from game.levels import SPICY, SWEET
from game.models import CustomQuestion, Question
from play import comfort, modes
from play import services as play
from play.cards import DatabaseCards

DATA = Path(settings.BASE_DIR) / "game" / "data" / "friends_audience.tsv"
MODES = ["questions", "truth", "challenge", "would", "mixed"]


def rows():
    with DATA.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t"))


def question_for(row):
    mode, kind = ("truth", "dare") if row["mode"] == "truth (dare)" else (row["mode"], row["kind"])
    found = Question.objects.filter(mode=mode, text=row["text"], level=SWEET)
    return found.filter(kind=kind) if kind else found


class ClassificationTests(TestCase):
    def test_the_file_is_the_owners(self):
        file = rows()
        self.assertEqual(len(file), 1738)
        self.assertEqual(sum(r["audience"] == FRIENDS_OK for r in file), 1404)
        self.assertEqual(sum(r["audience"] == COUPLE_ONLY for r in file), 334)

    def test_every_question_has_the_audience_the_file_gives_it(self):
        for row in rows():
            found = list(question_for(row).values_list("audience", flat=True))
            self.assertEqual(found, [row["audience"]], row["row"])

    def test_the_counts_in_the_database(self):
        # The classified bank; the owner's packs (game 0018) have a category.
        self.assertEqual(Question.objects.filter(audience=FRIENDS_OK, category="").count(), 1404)
        for_friends = Question.objects.filter(audience__in=FOR_FRIENDS)
        self.assertFalse(for_friends.filter(level=SPICY).exists())
        self.assertFalse(for_friends.filter(mode="spicy").exists())

    def test_a_new_question_is_couples_only(self):
        question = Question.objects.create(text="Brand new?", mode="questions", level=SWEET)
        self.assertEqual(question.audience, COUPLE_ONLY)


@mock.patch("play.modes.notify")
class FriendsSpaceTests(TestCase):
    def setUp(self):
        self.ann, self.cy, self.ben = (make_user(f"{n}@example.com") for n in ("ann", "cy", "ben"))
        self.f = couples.create_space(self.ann, FRIENDS)
        couples.redeem_invitation(self.cy, couples.create_invitation(self.ann, self.f))
        self.f.memberships.update(comfort=SPICY)  # Even if both had Spicy set.
        self.a = couples.create_couple(self.ben)
        self.a.memberships.update(comfort=SPICY)
        # Friends too, or friends only (game 0018): never couples only.
        self.friends_ok = {f"q:{pk}" for pk in
                           Question.objects.filter(audience__in=FOR_FRIENDS).values_list("pk", flat=True)}

    def test_only_questions_for_friends_in_every_mode(self, _):
        for mode in MODES:
            with self.subTest(mode=mode):
                keys = {card["key"] for card in DatabaseCards(self.f, mode).all()}
                self.assertTrue(keys)
                self.assertLessEqual(keys, self.friends_ok)

    def test_a_couple_still_gets_every_question_at_its_level(self, _):
        couple_keys = {card["key"] for card in DatabaseCards(self.a, "questions").all()}
        self.assertTrue(couple_keys - self.friends_ok)  # Couples-only ones too.

    def test_a_couples_only_card_cant_be_shown_by_its_key(self, _):
        couple_only = Question.objects.filter(audience=COUPLE_ONLY, level=SWEET, mode="questions").first()
        self.assertIsNone(DatabaseCards(self.f, "questions").get(f"q:{couple_only.pk}"))
        self.assertIsNotNone(DatabaseCards(self.a, "questions").get(f"q:{couple_only.pk}"))

    def test_every_room_deck_is_for_friends(self, _):
        for mode in MODES:
            with self.subTest(mode=mode):
                room = play.room_for(self.ann, self.f, modes.MODE_GAMES[mode], mode)
                deck = [key for key in room.state.get("deck", []) if key.startswith("q:")]
                self.assertLessEqual(set(deck), self.friends_ok)

    def test_its_own_questions_join_it_and_are_sweet(self, _):
        client = signed_in(self.ann)
        modes.start(self.ann, self.f, "questions")
        response = client.post(f"/api/s/{self.f.pk}/custom-questions/",
                               {"text": "Ours?", "mode": "questions", "level": SPICY}, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        question = CustomQuestion.objects.get(space=self.f)
        self.assertEqual(question.level, SWEET)
        self.assertIn(f"c:{question.pk}", {card["key"] for card in DatabaseCards(self.f, "questions").all()})

    def test_it_plays_at_sweet_and_the_level_cant_change(self, _):
        self.assertEqual(comfort.couple_level(self.f.pk), SWEET)
        with self.assertRaisesMessage(comfort.LevelError, "Friends spaces always play at Sweet."):
            comfort.set_level(self.ann, self.f, SPICY)
        self.assertEqual(comfort.couple_level(self.a.pk), SPICY)  # A couple's is unchanged.

    def test_spicy_only_is_refused(self, _):
        with self.assertRaisesMessage(modes.Invalid, "Spicy Only is for couple spaces."):
            modes.start(self.ann, self.f, "spicy")
        version = modes.start(self.ann, self.f, "questions")["version"]
        with self.assertRaisesMessage(modes.Invalid, "Spicy Only is for couple spaces."):
            modes.request_switch(self.ann, self.f, "spicy", version)
        with self.assertRaises(play.PlayError):
            play.room_for(self.ann, self.f, modes.MODE_GAMES["spicy"], "spicy")

    def test_the_pages_offer_no_spicy_choices(self, _):
        client = signed_in(self.ann)
        menu = client.get(f"/s/{self.f.pk}/modes/").content.decode()
        self.assertNotIn('data-mode="spicy"', menu)
        settings_page = client.get(f"/s/{self.f.pk}/settings/").content.decode()
        self.assertNotIn('value="set_comfort"', settings_page)
        self.assertIn('id="save-answers"', settings_page)  # Saved answers are allowed (same opt-in).
        play_page = client.get(f"/s/{self.f.pk}/play/?mode=questions").content.decode()
        self.assertIn('<fieldset id="new-level-choice" hidden>', play_page)
        self.assertEqual(client.get(f"/s/{self.f.pk}/play/?mode=spicy").status_code, 302)
        # A couple space keeps them all.
        ben = signed_in(self.ben)
        self.assertIn('data-mode="spicy"', ben.get(f"/s/{self.a.pk}/modes/").content.decode())
        self.assertIn('value="set_comfort"', ben.get(f"/s/{self.a.pk}/settings/").content.decode())
