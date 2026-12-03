"""Saved answers on screen (owner, 2026-11-26). The space page has "Save
our answers": each partner turns their own choice on or off and sees the
other's, since it's shared. /answers/ lists the couple's saved cards, newest
first, with both answers and their reactions; Spicy cards stay hidden while
the couple plays at Sweet. Either partner can delete a card, or all of
them, for both."""

import datetime
from unittest import mock

from django.test import Client, TestCase
from django.utils import timezone

from accounts.consents import CONSENT_KINDS, record_consents
from chat import crypto
from chat.tests import make_couple, with_chat_key
from couples.for_tests import page_of
from couples.models import Membership
from game.levels import SPICY, SWEET
from play import history, modes
from play.models import AnswerRecord, SavedAnswer, SavedReaction


def client_for(user, **kwargs):
    client = Client(**kwargs)
    client.force_login(user)
    return client


@with_chat_key
class Setup(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        for user in (self.ann, self.ben):
            record_consents(user, CONSENT_KINDS)

    def record(self, question, ann="Ann says", ben="Ben says", level=SWEET, couple=None, users=None, ago=0):
        record = AnswerRecord.objects.create(couple=couple or self.couple, card="q:1",
                                             question=crypto.encrypt(question), level=level)
        AnswerRecord.objects.filter(pk=record.pk).update(revealed_at=timezone.now() - datetime.timedelta(hours=ago))
        for user, text in zip(users or (self.ann, self.ben), (ann, ben)):
            SavedAnswer.objects.create(record=record, author=user, body=crypto.encrypt(text))
        return record

    def page(self, user):
        return client_for(user).get(page_of(user, "/answers/")).content.decode()


class SettingScreenTests(Setup):
    def space(self, user):
        """The setting is in Settings → Game."""
        return client_for(user).get(page_of(user, "/settings/")).content.decode()

    def test_off_for_both_at_first(self):
        html = self.space(self.ann)
        self.assertIn('id="save-answers"', html)
        self.assertIn("You: off", html)
        self.assertIn("Ben: off", html)
        self.assertIn('value="save_answers_on"', html)

    def test_each_partner_turns_their_own_on_and_sees_the_others(self):
        response = client_for(self.ann).post(f"/s/{self.couple.pk}/", {"action": "save_answers_on"})
        self.assertRedirects(response, f"/s/{self.couple.pk}/", fetch_redirect_response=False)
        self.assertEqual(history.choices(self.ann, self.couple), {"mine": True, "partner": False})
        self.assertIn("Ann: on", self.space(self.ben))
        self.assertIn("Not saving yet: you both need to turn it on.", self.space(self.ben))
        client_for(self.ben).post(f"/s/{self.couple.pk}/", {"action": "save_answers_on"})
        self.assertIn("Saving: your revealed answers in Questions and the Daily Question are kept.", self.space(self.ann))
        client_for(self.ann).post(f"/s/{self.couple.pk}/", {"action": "save_answers_off"})
        self.assertFalse(history.saving_on(self.couple.pk))
        self.assertIn('value="save_answers_on"', self.space(self.ann))

    def test_turning_it_on_needs_the_csrf_token(self):
        client_for(self.ann, enforce_csrf_checks=True).post(f"/s/{self.couple.pk}/", {"action": "save_answers_on"})
        self.assertFalse(history.choices(self.ann, self.couple)["mine"])

    def test_the_space_page_links_to_saved_answers(self):
        self.assertIn(f'href="/s/{self.couple.pk}/answers/"', self.space(self.ann))


class ListTests(Setup):
    def test_newest_first_with_both_answers_names_and_reactions(self):
        self.record("Older question?", "Old Ann", "Old Ben", ago=2)
        newer = self.record("Newer question?", "New Ann", "New Ben")
        SavedReaction.objects.create(answer=newer.answers.get(author=self.ben), user=self.ann, emoji="😍")
        html = self.page(self.ann)
        self.assertLess(html.index("Newer question?"), html.index("Older question?"))
        for text in ("New Ann", "New Ben", "Old Ann", "Old Ben", "😍"):
            self.assertIn(text, html)
        self.assertIn("<strong>You</strong>", html)
        self.assertIn("<strong>Ben</strong>", html)  # The partner's name, never "Your partner".

    def test_both_partners_see_the_same_cards(self):
        self.record("Shared?")
        self.assertIn("Shared?", self.page(self.ben))

    def test_never_another_couples(self):
        other, (cy, dee) = make_couple("cy@example.com", "dee@example.com")
        self.record("Theirs?", "Cy says", "Dee says", couple=other, users=(cy, dee))
        html = self.page(self.ann)
        self.assertNotIn("Theirs?", html)
        self.assertNotIn("Cy says", html)

    def test_spicy_cards_are_hidden_while_playing_at_sweet_and_come_back_at_spicy(self):
        self.record("Sweet one?")
        self.record("Spicy one?", "Hot Ann", "Hot Ben", level=SPICY)
        Membership.objects.filter(user=self.ben).update(comfort=SWEET)
        html = self.page(self.ann)
        self.assertIn("Sweet one?", html)
        self.assertNotIn("Spicy one?", html)
        self.assertNotIn("Hot Ann", html)
        self.assertIn("Spicy cards stay hidden while you play at Sweet.", html)
        Membership.objects.filter(user=self.ben).update(comfort=SPICY)
        self.assertIn("Spicy one?", self.page(self.ann))

    def test_an_unreadable_card_says_so(self):
        record = self.record("Lost?")
        AnswerRecord.objects.filter(pk=record.pk).update(question="not-a-token")
        self.assertIn("This card can&#x27;t be shown.", self.page(self.ann))

    def test_nothing_saved_yet(self):
        self.assertIn("No saved answers yet.", self.page(self.ann))

    def test_signed_out_and_single_users_cannot_open_it(self):
        self.assertEqual(Client().get("/answers/").status_code, 302)
        _, (solo,) = make_couple("solo@example.com")
        self.record("Not yours?")
        self.assertNotIn("Not yours?", self.page(solo))

    def test_never_stored_by_the_browser(self):
        self.assertIn("no-store", client_for(self.ann).get(page_of(self.ann, "/answers/"))["Cache-Control"])

    def test_the_questions_play_page_links_here_and_spicy_only_doesnt(self):
        with mock.patch("play.modes.notify"):
            modes.start(self.ann, self.couple, "questions")
            self.assertIn(f'href="/s/{self.couple.pk}/answers/"',
                          client_for(self.ann).get(page_of(self.ann, "/play/?mode=questions")).content.decode())
            cy_space, (cy, dee) = make_couple("cy@example.com", "dee@example.com")
            record_consents(cy, CONSENT_KINDS)
            modes.start(cy, cy_space, "spicy")
            self.assertNotIn("answers/", client_for(cy).get(page_of(cy, "/play/?mode=spicy")).content.decode())


class DeleteTests(Setup):
    def post(self, user, data, **kwargs):
        return client_for(user, **kwargs).post(page_of(user, "/answers/"), data)

    def test_either_partner_deletes_a_card_for_both(self):
        one, two = self.record("One?"), self.record("Two?")
        response = self.post(self.ben, {"action": "delete", "record": one.pk})
        self.assertRedirects(response, f"/s/{self.couple.pk}/answers/", fetch_redirect_response=False)
        self.assertEqual(list(AnswerRecord.objects.values_list("pk", flat=True)), [two.pk])
        self.assertEqual(SavedAnswer.objects.filter(record_id=one.pk).count(), 0)
        self.assertNotIn("One?", self.page(self.ann))

    def test_another_couples_card_cannot_be_deleted(self):
        other, (cy, dee) = make_couple("cy@example.com", "dee@example.com")
        theirs = self.record("Theirs?", couple=other, users=(cy, dee))
        self.post(self.ann, {"action": "delete", "record": theirs.pk})
        self.assertTrue(AnswerRecord.objects.filter(pk=theirs.pk).exists())

    def test_delete_all_needs_the_box_ticked(self):
        self.record("One?")
        self.post(self.ann, {"action": "delete_all"})
        self.assertEqual(AnswerRecord.objects.count(), 1)

    def test_delete_all_removes_every_card_including_hidden_ones(self):
        self.record("Sweet?")
        self.record("Spicy?", level=SPICY)
        Membership.objects.filter(user=self.ben).update(comfort=SWEET)
        other, (cy, dee) = make_couple("cy@example.com", "dee@example.com")
        theirs = self.record("Theirs?", couple=other, users=(cy, dee))
        self.post(self.ann, {"action": "delete_all", "confirm": "yes"})
        self.assertEqual(list(AnswerRecord.objects.values_list("pk", flat=True)), [theirs.pk])
        self.assertEqual(SavedAnswer.objects.filter(record__couple=self.couple).count(), 0)

    def test_deleting_needs_the_csrf_token(self):
        one = self.record("One?")
        self.assertEqual(self.post(self.ann, {"action": "delete", "record": one.pk},
                                   enforce_csrf_checks=True).status_code, 403)
        self.assertTrue(AnswerRecord.objects.filter(pk=one.pk).exists())

    def test_turning_saving_off_keeps_the_cards(self):
        self.record("Kept?")
        client_for(self.ann).post(f"/s/{self.couple.pk}/", {"action": "save_answers_off"})
        self.assertIn("Kept?", self.page(self.ann))
