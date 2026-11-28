"""Reviewing custom questions from before comfort levels (owner, 2026-11-26).
They count as Spicy until reviewed, so a Sweet couple doesn't see them
silently disappear: the space page says "You have N custom questions to
review" while there are some, and lists them with a keyword-rule
suggestion already chosen. The author confirms; either partner may when the
author isn't known. A question confirmed at or below the couple's level
joins their open games."""

import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase

from accounts.consents import CONSENT_KINDS, record_consents
from couples import services as couples
from couples.for_tests import page_of
from couples.models import Membership
from game import levels
from game.levels import SPICY, SWEET
from game.models import CustomQuestion
from play import modes, services


def make_couple(*emails):
    users = [get_user_model().objects.create_user(email=e, password="a-long-passphrase-1",
                                                  display_name=e.split("@")[0].title()) for e in emails]
    for user in users:
        record_consents(user, CONSENT_KINDS)
    couple = couples.create_couple(users[0])
    for user in users[1:]:
        couples.redeem_invitation(user, couples.create_invitation(users[0], couple))
    return couple, users


def client_for(user, **kwargs):
    client = Client(**kwargs)
    client.force_login(user)
    return client


class SuggestionTests(TestCase):
    def test_explicit_words_suggest_spicy(self):
        for text in ["What's your favourite sex position?", "Describe your wildest fantasy in bed",
                     "Have you ever sent a nude?", "What turns you on the most?", "Take off one piece of clothing",
                     "Kiss my neck slowly", "What's your biggest kink?", "SEXY dance for me"]:
            self.assertEqual(levels.suggest(text), SPICY, text)

    def test_everything_else_suggests_sweet(self):
        for text in ["What's your favourite memory of us?", "Where should we travel next?",
                     "Cook me breakfast tomorrow", "Who is the better driver?", "Essex or Sussex for a holiday?"]:
            self.assertEqual(levels.suggest(text), SWEET, text)


class ReviewSetup(TestCase):
    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        # Reviewing matters while they play Sweet: "Keep it sweet" on.
        Membership.objects.filter(couple=self.couple).update(comfort=SWEET)
        patcher = mock.patch("play.modes.notify")
        patcher.start()
        self.addCleanup(patcher.stop)

    def custom(self, text, author=None, level=None, mode="questions"):
        return CustomQuestion.objects.create(space=self.couple, text=text, mode=mode, author=author, level=level)

    @staticmethod
    def banner(html):
        match = re.search(r"You have (\d+) custom questions? to review", html)
        return int(match.group(1)) if match else None


class ReviewListTests(ReviewSetup):
    def test_each_partner_reviews_their_own_and_the_unknown_ones(self):
        self.custom("Ann first?", self.ann)
        self.custom("Ann second?", self.ann)
        self.custom("Ben only?", self.ben)
        self.custom("Whose?")
        self.custom("Already done?", self.ann, level=SWEET)
        self.assertEqual(self.banner(client_for(self.ann).get(page_of(self.ann, "/space/")).content.decode()), 3)
        self.assertEqual(self.banner(client_for(self.ben).get(page_of(self.ben, "/space/")).content.decode()), 2)
        # The list itself is in Settings → Game.
        ann = client_for(self.ann).get(page_of(self.ann, "/settings/")).content.decode()
        ben = client_for(self.ben).get(page_of(self.ben, "/settings/")).content.decode()
        self.assertIn("Ann first?", ann)
        self.assertNotIn("Ben only?", ann)
        self.assertIn("Whose?", ben)
        self.assertNotIn("Already done?", ann)

    def test_the_banner_shows_only_while_keep_it_sweet_is_on(self):
        self.custom("Ann first?", self.ann)
        Membership.objects.filter(couple=self.couple).update(comfort=SPICY)  # Off for both.
        self.assertIsNone(self.banner(client_for(self.ann).get(page_of(self.ann, "/space/")).content.decode()))
        self.assertIn("Ann first?", client_for(self.ann).get(page_of(self.ann, "/settings/")).content.decode())
        Membership.objects.filter(user=self.ben).update(comfort=SWEET)  # Either one turns it on.
        self.assertEqual(self.banner(client_for(self.ann).get(page_of(self.ann, "/space/")).content.decode()), 1)

    def test_one_question_is_singular_and_none_shows_no_banner(self):
        self.custom("Only one?", self.ann)
        html = client_for(self.ann).get(page_of(self.ann, "/space/")).content.decode()
        self.assertIn("You have 1 custom question to review", html)
        self.assertIsNone(self.banner(client_for(self.ben).get(page_of(self.ben, "/space/")).content.decode()))

    def test_the_suggestion_is_already_chosen(self):
        hot = self.custom("What turns you on?", self.ann)
        mild = self.custom("Favourite film?", self.ann)
        html = client_for(self.ann).get(page_of(self.ann, "/settings/")).content.decode()
        self.assertRegex(html, rf'name="level-{hot.pk}" value="spicy" checked')
        self.assertRegex(html, rf'name="level-{mild.pk}" value="sweet" checked')


class ReviewSaveTests(ReviewSetup):
    def post(self, user, data, **kwargs):
        return client_for(user, **kwargs).post(page_of(user, "/space/"), {"action": "review_questions", **data})

    def test_the_author_confirms_levels(self):
        one, two = self.custom("One?", self.ann), self.custom("Two?", self.ann)
        response = self.post(self.ann, {f"level-{one.pk}": SWEET, f"level-{two.pk}": SPICY})
        self.assertRedirects(response, f"/s/{self.couple.pk}/", fetch_redirect_response=False)
        one.refresh_from_db()
        two.refresh_from_db()
        self.assertEqual((one.level, two.level), (SWEET, SPICY))
        self.assertIsNone(self.banner(client_for(self.ann).get(page_of(self.ann, "/space/")).content.decode()))

    def test_either_partner_may_confirm_when_the_author_is_unknown(self):
        whose = self.custom("Whose?")
        self.post(self.ben, {f"level-{whose.pk}": SWEET})
        whose.refresh_from_db()
        self.assertEqual(whose.level, SWEET)

    def test_nobody_else_can_set_a_level(self):
        bens = self.custom("Ben's?", self.ben)
        other_couple, (cy,) = make_couple("cy@example.com")
        theirs = CustomQuestion.objects.create(space=other_couple, text="Theirs?", mode="questions")
        done = self.custom("Done?", self.ann, level=SPICY)
        self.post(self.ann, {f"level-{bens.pk}": SWEET, f"level-{theirs.pk}": SWEET, f"level-{done.pk}": SWEET})
        for question in (bens, theirs, done):
            question.refresh_from_db()
        self.assertEqual((bens.level, theirs.level, done.level), (None, None, SPICY))

    def test_an_unknown_level_changes_nothing(self):
        one = self.custom("One?", self.ann)
        self.post(self.ann, {f"level-{one.pk}": "extreme"})
        one.refresh_from_db()
        self.assertIsNone(one.level)

    def test_the_form_needs_the_csrf_token(self):
        one = self.custom("One?", self.ann)
        self.assertEqual(self.post(self.ann, {f"level-{one.pk}": SWEET}, enforce_csrf_checks=True).status_code, 403)
        one.refresh_from_db()
        self.assertIsNone(one.level)

    def test_a_question_confirmed_sweet_joins_a_sweet_couples_open_game(self):
        sweet, spicy = self.custom("Sweet one?", self.ann), self.custom("Spicy one?", self.ann)
        modes.start(self.ann, self.couple, "questions")
        room = services.room_for(self.ann, self.couple, "answer_reveal", "questions")
        self.assertNotIn(f"c:{sweet.pk}", room.state["deck"])  # Unreviewed: counted as Spicy.
        self.post(self.ann, {f"level-{sweet.pk}": SWEET, f"level-{spicy.pk}": SPICY})
        room.refresh_from_db()
        self.assertIn(f"c:{sweet.pk}", room.state["deck"])
        self.assertNotIn(f"c:{spicy.pk}", room.state["deck"])

    def test_at_spicy_nothing_moves(self):
        Membership.objects.filter(couple=self.couple).update(comfort=SPICY)
        one = self.custom("One?", self.ann)
        modes.start(self.ann, self.couple, "questions")
        room = services.room_for(self.ann, self.couple, "answer_reveal", "questions")
        version = room.version
        self.post(self.ann, {f"level-{one.pk}": SPICY})
        room.refresh_from_db()
        self.assertEqual(room.version, version)
        self.assertEqual(room.state["deck"].count(f"c:{one.pk}"), 1)
