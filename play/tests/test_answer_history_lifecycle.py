"""Saved answers over their lifetime (owner, 2026-11-26).
- Download my data: your own answers always; a saved card in full (with
  your partner's answer and reactions) only at or below the level the
  couple plays at. Above it, only your own answer, without the card.
- Deleting your account deletes your answers and reactions when the account
  is purged; your partner's stay with the space until it is deleted.
- A closed space's cards can't be opened, are in each member's download
  during its 30 days, and are deleted with the space.
- Rotating the chat keys re-encrypts saved cards too."""

import datetime
import json
from io import StringIO

from cryptography.fernet import Fernet
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts import deletion
from accounts.consents import CONSENT_KINDS, record_consents
from accounts.export import export_for
from chat import crypto
from chat.tests import TEST_KEY, make_couple, with_chat_key
from couples import services as couples
from couples.models import CLOSED_SPACE_RETENTION, Couple, Membership
from game.levels import SPICY, SWEET
from play.models import AnswerRecord, SavedAnswer, SavedReaction


@with_chat_key
class Setup(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        for user in (self.ann, self.ben):
            record_consents(user, CONSENT_KINDS)

    def record(self, question, ann="Ann says", ben="Ben says", level=SWEET):
        record = AnswerRecord.objects.create(couple=self.couple, card="q:1", question=crypto.encrypt(question),
                                             level=level)
        answers = {user: SavedAnswer.objects.create(record=record, author=user, body=crypto.encrypt(text))
                   for user, text in ((self.ann, ann), (self.ben, ben))}
        return record, answers

    def saved(self, user):
        return export_for(user)["spaces"][0]["saved_answers"]


class ExportTests(Setup):
    def test_a_card_in_full_with_both_answers_and_reactions(self):
        _, answers = self.record("Favourite trip?", "Lagos", "Accra")
        SavedReaction.objects.create(answer=answers[self.ben], user=self.ann, emoji="😍")
        [card] = self.saved(self.ann)
        self.assertEqual(card["question"], "Favourite trip?")
        self.assertEqual(card["level"], SWEET)
        self.assertEqual(card["answers"], [
            {"yours": True, "text": "Lagos", "reactions": []},
            {"yours": False, "text": "Accra", "reactions": [{"yours": True, "emoji": "😍"}]},
        ])
        self.assertIn("saved_at", card)

    def test_above_the_level_only_your_own_answer(self):
        _, answers = self.record("Spicy one?", "Ann's spicy", "Ben's spicy", level=SPICY)
        SavedReaction.objects.create(answer=answers[self.ann], user=self.ben, emoji="🔥")  # Part of the card.
        Membership.objects.filter(user=self.ben).update(comfort=SWEET)
        [card] = self.saved(self.ann)
        self.assertIsNone(card["question"])
        self.assertEqual(card["answers"], [{"yours": True, "text": "Ann's spicy", "reactions": []}])
        self.assertNotIn("Ben's spicy", json.dumps(export_for(self.ann)))
        self.assertNotIn("Spicy one?", json.dumps(export_for(self.ann)))

    def test_never_stored_readable_in_the_export_either_way(self):
        self.record("Readable?")
        self.assertIn("Readable?", json.dumps(export_for(self.ben)))  # Decrypted for its owner.

    def test_a_closed_space_is_in_the_download_during_its_30_days(self):
        self.record("Before closing?", "Mine", "Theirs")
        couples.close_couple(self.ann, self.couple)
        answers = f"/s/{self.couple.pk}/answers/"
        self.assertEqual(Client().get(answers).status_code, 302)
        client = Client()
        client.force_login(self.ann)
        self.assertEqual(client.get(answers).status_code, 404)  # Can't be opened.
        self.assertEqual(self.saved(self.ben)[0]["question"], "Before closing?")


class DeletionTests(Setup):
    def test_deleting_an_account_deletes_its_answers_and_reactions_and_keeps_the_partners(self):
        record, answers = self.record("Ours?", "Ann's words", "Ben's words")
        SavedReaction.objects.create(answer=answers[self.ben], user=self.ann, emoji="😍")
        SavedReaction.objects.create(answer=answers[self.ann], user=self.ben, emoji="👍")
        deletion.request_deletion(self.ann)
        deletion.purge_due(now=timezone.now() + deletion.DELETION_GRACE + datetime.timedelta(minutes=1))
        self.assertEqual([crypto.decrypt(a.body) for a in SavedAnswer.objects.filter(record=record)],
                         ["Ben's words"])
        self.assertFalse(SavedReaction.objects.filter(emoji="😍").exists())  # Ann's reaction went with her.
        self.assertEqual(self.saved(self.ben)[0]["answers"], [{"yours": True, "text": "Ben's words",
                                                               "reactions": []}])

    def test_a_closed_space_is_deleted_with_its_saved_cards(self):
        self.record("Gone with the space?")
        couples.close_couple(self.ann, self.couple)
        later = Couple.objects.get(pk=self.couple.pk).closed_at + CLOSED_SPACE_RETENTION + datetime.timedelta(minutes=1)
        deletion.purge_due(now=later)
        self.assertFalse(AnswerRecord.objects.exists())
        self.assertFalse(SavedAnswer.objects.exists())

    def test_the_partner_is_told_their_saved_answers_went_too(self):
        self.record("Ours?")
        deletion.request_deletion(self.ann)
        deletion.purge_due(now=timezone.now() + deletion.DELETION_GRACE + datetime.timedelta(minutes=1))
        client = Client()
        client.force_login(self.ben)
        html = " ".join(client.get("/spaces/").content.decode().split())  # No space left: the hub.
        self.assertIn("Their messages, reactions, saved answers, Daily Question answers and the questions they wrote have been "
                      "permanently deleted.", html)


class StaffTests(TestCase):
    def test_the_admin_never_shows_saved_answers(self):
        from django.contrib import admin
        for model in (AnswerRecord, SavedAnswer, SavedReaction):
            self.assertNotIn(model, admin.site._registry)


class RotationTests(Setup):
    def test_rotating_the_keys_re_encrypts_saved_cards(self):
        record, answers = self.record("Rotate me?", "Mine", "Theirs")
        new_key = Fernet.generate_key().decode()
        out = StringIO()
        with override_settings(CHAT_ENCRYPTION_KEYS=[new_key, TEST_KEY]):
            call_command("rotate_chat_keys", stdout=out)
        self.assertIn("Saved answers: re-encrypted 1 cards and 2 answers.", out.getvalue())
        with override_settings(CHAT_ENCRYPTION_KEYS=[new_key]):  # The old key is gone.
            record.refresh_from_db()
            self.assertEqual(crypto.decrypt(record.question), "Rotate me?")
            self.assertEqual(sorted(crypto.decrypt(a.body) for a in SavedAnswer.objects.all()), ["Mine", "Theirs"])

    def test_unreadable_saved_cards_are_counted_and_left(self):
        record, _ = self.record("Readable?")
        AnswerRecord.objects.filter(pk=record.pk).update(question="gAAAAAbroken")
        out = StringIO()
        call_command("rotate_chat_keys", stdout=out)
        self.assertIn("Saved answers: re-encrypted 0 cards and 2 answers; 1 could not be decrypted and were "
                      "left as they are.", out.getvalue())
        self.assertEqual(AnswerRecord.objects.get(pk=record.pk).question, "gAAAAAbroken")
