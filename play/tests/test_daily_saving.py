"""Saving Daily Question answers through "Save our answers" (checkpoint 4;
docs/DAILY_QUESTION_PLAN.md §4, §4.1).

- The same switch as Questions: a revealed day is saved only while both
  members have it on. Saved days are encrypted, sit in /answers/ next to
  Questions cards (marked Daily Question), and are in Download my data.
- Turning saving on while a revealed day is still showing saves that day.
- Reactions on a saved day follow the live ones until the day goes.
- A saved day outlives the live answers' deletion; an unsaved one doesn't.
- A lone answer is never saved, even with saving on.
- Turning it off stops saving and keeps what's saved; deleting a saved day
  leaves the live answers alone."""

import datetime
import json
from unittest import mock

from django.test import Client, TestCase

from accounts.export import export_for
from chat import crypto
from chat.tests import make_couple, with_chat_key
from couples.models import Couple, Membership
from game.audience import FRIENDS_OK
from game.levels import SWEET
from game.models import DAILY, Question
from play import daily, days, history
from play.models import AnswerRecord, DailyAnswer, SavedAnswer, SavedReaction

ZONE = "Africa/Lagos"
NOON = datetime.datetime(2026, 12, 2, 11, 0, tzinfo=datetime.timezone.utc)
TODAY = datetime.date(2026, 12, 2)
ANN_SAYS, BEN_SAYS = "Ann's saved words 51ab", "Ben's saved words 9d2e"


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


@with_chat_key
class Setup(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        Couple.objects.filter(pk=self.couple.pk).update(day_zone=ZONE)
        self.couple.refresh_from_db()
        Question.objects.filter(mode=DAILY).delete()
        Question.objects.create(text="What made you smile today?", mode=DAILY, depth=1, level=SWEET,
                                audience=FRIENDS_OK, stage="any")
        daily.open_today(self.couple, now=NOON)

    def saving(self, ann=True, ben=True):
        history.set_saving(self.ann, self.couple, ann)
        history.set_saving(self.ben, self.couple, ben)

    def reveal(self, now=NOON):
        daily.answer(self.ann, self.couple, TODAY, ANN_SAYS, now=now)
        daily.answer(self.ben, self.couple, TODAY, BEN_SAYS, now=now)

    def record(self):
        return AnswerRecord.objects.filter(couple=self.couple, card__startswith="d:").first()


class SavingTests(Setup):
    def test_both_on_saves_the_revealed_day_encrypted(self):
        self.saving()
        self.reveal()
        record = self.record()
        day = daily.DailyDay.objects.get()
        self.assertEqual(record.card, f"d:{day.pk}")
        self.assertEqual(record.level, SWEET)
        self.assertEqual(crypto.decrypt(record.question), "What made you smile today?")
        answers = {a.author_id: a for a in SavedAnswer.objects.filter(record=record)}
        self.assertEqual({k: crypto.decrypt(a.body) for k, a in answers.items()},
                         {self.ann.pk: ANN_SAYS, self.ben.pk: BEN_SAYS})
        for stored in (record.question, *[a.body for a in answers.values()]):
            self.assertNotIn("51ab", stored)
            self.assertNotIn("smile", stored)

    def test_one_off_saves_nothing(self):
        self.saving(ann=True, ben=False)
        self.reveal()
        self.assertIsNone(self.record())

    def test_a_lone_answer_is_never_saved(self):
        self.saving()
        daily.answer(self.ann, self.couple, TODAY, ANN_SAYS, now=NOON)
        self.assertIsNone(self.record())
        daily.expire(now=days.closes_at(ZONE, TODAY))
        self.assertIsNone(self.record())
        self.assertFalse(SavedAnswer.objects.exists())

    def test_a_saved_day_outlives_the_live_answers(self):
        self.saving()
        self.reveal()
        daily.expire(now=days.closes_at(ZONE, TODAY))
        self.assertFalse(DailyAnswer.objects.exists())
        self.assertEqual(SavedAnswer.objects.filter(record=self.record()).count(), 2)

    def test_an_unsaved_day_is_gone_for_good(self):
        self.reveal()
        daily.expire(now=days.closes_at(ZONE, TODAY))
        self.assertFalse(DailyAnswer.objects.exists())
        self.assertFalse(AnswerRecord.objects.exists())

    def test_saved_once_however_often_things_happen(self):
        self.saving()
        self.reveal()
        self.saving()  # On again: still one record.
        self.assertEqual(AnswerRecord.objects.count(), 1)


class TurningOnLaterTests(Setup):
    def setUp(self):
        super().setUp()
        # Turning saving on looks at the real clock (history.set_saving): keep
        # it on this test's day, or the test stops working once 2 Dec 2026's
        # question has really closed (it did, on 4 Dec).
        clock = mock.patch("django.utils.timezone.now", return_value=NOON)
        clock.start()
        self.addCleanup(clock.stop)

    def test_turning_on_while_the_day_shows_saves_it_with_its_reactions(self):
        self.reveal()
        daily.react(self.ann, self.couple, TODAY, "😂", now=NOON)
        self.assertIsNone(self.record())
        history.set_saving(self.ann, self.couple, True)
        self.assertIsNone(self.record())  # Only one of them.
        history.set_saving(self.ben, self.couple, True)
        record = self.record()
        self.assertIsNotNone(record)
        reaction = SavedReaction.objects.get(answer__record=record)
        self.assertEqual((reaction.user, reaction.answer.author, reaction.emoji), (self.ann, self.ben, "😂"))

    def test_turning_on_after_the_day_went_saves_nothing(self):
        self.reveal()
        daily.expire(now=days.closes_at(ZONE, TODAY))
        self.saving()
        self.assertIsNone(self.record())

    def test_from_the_settings_page_too(self):
        self.reveal()
        history.set_saving(self.ann, self.couple, True)
        client_for(self.ben).post(f"/s/{self.couple.pk}/", {"action": "save_answers_on"})
        self.assertIsNotNone(self.record())


class ReactionTests(Setup):
    def test_reactions_follow_the_live_day(self):
        self.saving()
        self.reveal()
        daily.react(self.ben, self.couple, TODAY, "😍", now=NOON)
        daily.react(self.ann, self.couple, TODAY, "🔥", now=NOON)
        saved = {(r.user_id, r.answer.author_id, r.emoji) for r in SavedReaction.objects.all()}
        self.assertEqual(saved, {(self.ben.pk, self.ann.pk, "😍"), (self.ann.pk, self.ben.pk, "🔥")})
        daily.react(self.ben, self.couple, TODAY, "😂", now=NOON)  # Changed.
        daily.react(self.ann, self.couple, TODAY, "🔥", now=NOON)  # Taken back.
        saved = {(r.user_id, r.emoji) for r in SavedReaction.objects.all()}
        self.assertEqual(saved, {(self.ben.pk, "😂")})

    def test_a_deleted_saved_day_isnt_brought_back_by_a_reaction(self):
        self.saving()
        self.reveal()
        history.delete_record(self.ann, self.couple, self.record().pk)
        daily.react(self.ben, self.couple, TODAY, "😍", now=NOON)
        self.assertFalse(AnswerRecord.objects.exists())
        self.assertEqual(DailyAnswer.objects.count(), 2)  # The live day is untouched.


class OffTests(Setup):
    def test_turning_off_stops_saving_and_keeps_what_is_saved(self):
        self.saving()
        self.reveal()
        history.set_saving(self.ben, self.couple, False)
        self.assertIsNotNone(self.record())
        tomorrow = NOON + datetime.timedelta(days=1)
        Question.objects.create(text="Second?", mode=DAILY, depth=1, level=SWEET, audience=FRIENDS_OK, stage="any")
        daily.open_today(self.couple, now=tomorrow)
        day2 = TODAY + datetime.timedelta(days=1)
        daily.answer(self.ann, self.couple, day2, "A2", now=tomorrow)
        daily.answer(self.ben, self.couple, day2, "B2", now=tomorrow)
        self.assertEqual(AnswerRecord.objects.count(), 1)


class WhereItShowsTests(Setup):
    def test_in_saved_answers_marked_daily_question(self):
        self.saving()
        self.reveal()
        html = " ".join(client_for(self.ann).get(f"/s/{self.couple.pk}/answers/").content.decode().split())
        self.assertIn("What made you smile today?", html)
        self.assertIn(ANN_SAYS.replace("'", "&#x27;"), html)
        self.assertIn("Daily Question", html)

    def test_in_download_my_data(self):
        self.saving()
        self.reveal()
        [card] = export_for(self.ben)["spaces"][0]["saved_answers"]
        self.assertEqual(card["from"], "daily_question")
        self.assertEqual(card["question"], "What made you smile today?")
        self.assertEqual({a["text"] for a in card["answers"]}, {ANN_SAYS, BEN_SAYS})

    def test_the_page_says_whether_it_is_kept(self):
        self.reveal()
        page = f"/s/{self.couple.pk}/daily/"
        from unittest import mock

        with mock.patch("django.utils.timezone.now", return_value=NOON):
            html = " ".join(client_for(self.ann).get(page).content.decode().split())
            self.assertIn("These answers disappear on", html)
            self.assertIn("Turn on Save our answers to keep them.", html)
            self.assertIn(f'href="/s/{self.couple.pk}/settings/#save-answers"', html)
            self.saving()
            html = " ".join(client_for(self.ann).get(page).content.decode().split())
        self.assertIn("Saved to your answers.", html)
        self.assertNotIn("These answers disappear", html)

    def test_the_settings_switch_mentions_the_daily_question(self):
        html = " ".join(client_for(self.ann).get(f"/s/{self.couple.pk}/settings/").content.decode().split())
        self.assertIn("Questions and the Daily Question", html)

    def test_the_data_export_lists_saved_daily_days_once(self):
        self.saving()
        self.reveal()
        exported = json.dumps(export_for(self.ann))
        self.assertEqual(exported.count(BEN_SAYS), 2)  # Live (revealed) day, and the saved card.
