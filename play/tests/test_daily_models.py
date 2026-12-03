"""The Daily Question's tables and its question set (docs/DAILY_QUESTION_PLAN.md
§7, §8; checkpoint 2). The set starts empty: its questions are loaded only
after the owner has approved them.

- A Daily question is a bank question with mode "daily" and a depth (1-3).
  Only Daily questions have a depth.
- Daily questions never reach a game: not in any play mode, not in Mixed,
  not by their card key, not as a custom question's mode.
- One day per space per space day; one answer per person per day,
  encrypted; one reaction per person per answer.
- Everything goes with the space or the account; answers are re-encrypted
  when the chat keys rotate; the admin never shows them."""

import datetime
from io import StringIO

from cryptography.fernet import Fernet
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts import deletion
from chat import crypto
from chat.tests import TEST_KEY, make_couple, with_chat_key
from couples import services as couples
from couples.models import CLOSED_SPACE_RETENTION, Couple
from game.audience import FRIENDS_OK
from game.levels import SWEET
from game.models import DAILY, PLAY_MODES, Question
from game.serializers import QuestionInputSerializer
from play import modes
from play.cards import DatabaseCards
from play.models import DailyAnswer, DailyDay, DailyReaction

DAY = datetime.date(2026, 12, 2)


def daily_question(text="What made you smile today?", depth=1, audience=FRIENDS_OK, level=SWEET):
    return Question.objects.create(text=text, mode=DAILY, depth=depth, audience=audience, level=level)


class QuestionSetTests(TestCase):
    def test_the_set_holds_only_the_owners_packs(self):
        # Empty until the owner approved the packs (game 0018, 2026-12-02).
        self.assertFalse(Question.objects.filter(mode=DAILY, category="").exists())
        self.assertFalse(Question.objects.exclude(mode=DAILY).filter(depth__isnull=False).exists())

    def test_a_daily_question_has_a_depth_from_1_to_3(self):
        for depth in (1, 2, 3):
            daily_question(f"Depth {depth}?", depth=depth)
        for bad in (None, 0, 4):
            with self.subTest(bad), self.assertRaises(IntegrityError), transaction.atomic():
                daily_question("Bad?", depth=bad)

    def test_only_daily_questions_have_a_depth(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Question.objects.create(text="Deep game card?", mode="questions", depth=2)
        self.assertIsNone(Question.objects.create(text="Game card?", mode="questions").depth)

    def test_daily_is_not_a_play_mode(self):
        self.assertNotIn(DAILY, dict(Question.MODES))
        self.assertNotIn(DAILY, dict(PLAY_MODES))
        self.assertNotIn(DAILY, modes.LABELS)
        self.assertNotIn(DAILY, dict(QuestionInputSerializer().fields["mode"].choices))


class NeverInAGameTests(TestCase):
    def setUp(self):
        self.couple, _ = make_couple("ann@example.com", "ben@example.com")
        self.couple.memberships.update(comfort=SWEET)
        self.friends, _ = make_couple("cy@example.com", "dee@example.com")
        Couple.objects.filter(pk=self.friends.pk).update(kind="friends")
        self.friends.refresh_from_db()
        self.daily = daily_question("Only for the Daily Question?")

    def test_not_in_any_deck(self):
        for space in (self.couple, self.friends):
            for mode, _ in Question.MODES:
                with self.subTest(space=space.kind, mode=mode):
                    texts = [card["text"] for card in DatabaseCards(space, mode).all()]
                    self.assertNotIn(self.daily.text, texts)

    def test_not_by_its_card_key(self):
        for mode, _ in Question.MODES:
            self.assertIsNone(DatabaseCards(self.couple, mode).get(f"q:{self.daily.pk}"))


@with_chat_key
class TableTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.question = daily_question()

    def day(self, date=DAY, couple=None):
        return DailyDay.objects.create(couple=couple or self.couple, date=date, question=self.question)

    def answer(self, day, user, text):
        return DailyAnswer.objects.create(day=day, author=user, body=crypto.encrypt(text))

    def test_one_day_per_space_per_date(self):
        self.day()
        self.day(DAY + datetime.timedelta(days=1))
        other, _ = make_couple("cy@example.com", "dee@example.com")
        self.day(couple=other)  # The same date in another space.
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.day()

    def test_a_new_day_is_open_and_unanswered(self):
        day = self.day()
        self.assertIsNotNone(day.opened_at)
        self.assertIsNone(day.both_answered_at)

    def test_one_answer_each_stored_encrypted(self):
        day = self.day()
        self.answer(day, self.ann, "Ann's secret answer")
        stored = DailyAnswer.objects.get(author=self.ann)
        self.assertNotIn("secret", stored.body)
        self.assertEqual(crypto.decrypt(stored.body), "Ann's secret answer")
        self.assertIsNotNone(stored.answered_at)
        self.answer(day, self.ben, "Ben's")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.answer(day, self.ann, "Again")

    def test_one_reaction_each_per_answer(self):
        bens = self.answer(self.day(), self.ben, "Ben's")
        DailyReaction.objects.create(answer=bens, user=self.ann, emoji="😍")
        with self.assertRaises(IntegrityError), transaction.atomic():
            DailyReaction.objects.create(answer=bens, user=self.ann, emoji="🔥")

    def test_a_day_outlives_its_question(self):
        day = self.day()
        self.question.delete()
        day.refresh_from_db()
        self.assertIsNone(day.question)

    def test_deleting_an_account_deletes_its_answers_and_reactions(self):
        day = self.day()
        anns = self.answer(day, self.ann, "Ann's")
        bens = self.answer(day, self.ben, "Ben's")
        DailyReaction.objects.create(answer=bens, user=self.ann, emoji="😍")
        DailyReaction.objects.create(answer=anns, user=self.ben, emoji="👍")
        deletion.request_deletion(self.ann)
        deletion.purge_due(now=timezone.now() + deletion.DELETION_GRACE + datetime.timedelta(minutes=1))
        self.assertEqual([crypto.decrypt(a.body) for a in DailyAnswer.objects.all()], ["Ben's"])
        self.assertFalse(DailyReaction.objects.exists())

    def test_a_closed_space_is_deleted_with_its_days(self):
        day = self.day()
        DailyReaction.objects.create(answer=self.answer(day, self.ben, "Ben's"), user=self.ann, emoji="😍")
        couples.close_couple(self.ann, self.couple)
        later = Couple.objects.get(pk=self.couple.pk).closed_at + CLOSED_SPACE_RETENTION + datetime.timedelta(minutes=1)
        deletion.purge_due(now=later)
        for model in (DailyDay, DailyAnswer, DailyReaction):
            self.assertFalse(model.objects.exists(), model.__name__)

    def test_rotating_the_keys_re_encrypts_daily_answers(self):
        day = self.day()
        self.answer(day, self.ann, "Mine")
        self.answer(day, self.ben, "Theirs")
        new_key = Fernet.generate_key().decode()
        out = StringIO()
        with override_settings(CHAT_ENCRYPTION_KEYS=[new_key, TEST_KEY]):
            call_command("rotate_chat_keys", stdout=out)
        self.assertIn("Daily Question: re-encrypted 2 answers.", out.getvalue())
        with override_settings(CHAT_ENCRYPTION_KEYS=[new_key]):  # The old key is gone.
            self.assertEqual(sorted(crypto.decrypt(a.body) for a in DailyAnswer.objects.all()), ["Mine", "Theirs"])

    def test_the_admin_never_shows_them(self):
        from django.contrib import admin

        for model in (DailyDay, DailyAnswer, DailyReaction):
            self.assertNotIn(model, admin.site._registry)
