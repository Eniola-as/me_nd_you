"""Moments: wins and thank-yous (play.notes) and dates (play.moments)."""

import datetime

from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone

from accounts.export import export_for
from chat import crypto
from chat.tests import make_couple, with_chat_key
from notifications.models import Notification
from play import history, moments, notes
from play.models import AnswerRecord, SavedAnswer, SpaceDate, SpaceNote

D = datetime.date


class DateWordsTests(SimpleTestCase):
    def test_how_far_away_a_date_is(self):
        today = D(2026, 12, 24)
        for date, yearly, words in [
            (D(2026, 12, 24), False, "Today"), (D(2026, 12, 25), False, "Tomorrow"),
            (D(2027, 1, 5), False, "In 12 days"), (D(2026, 12, 23), False, "1 day ago"),
            (D(2024, 12, 24), True, "Today. 2 years!"), (D(2024, 12, 23), True, "In 364 days"),
            (D(2024, 2, 29), True, "In 66 days"),  # 28 February in a year without a 29th.
        ]:
            with self.subTest(date=date, yearly=yearly):
                self.assertEqual(moments.describe(date, yearly, today), words)


@with_chat_key
class MomentsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.ann_web, self.ben_web = Client(), Client()
        self.ann_web.force_login(self.ann)
        self.ben_web.force_login(self.ben)
        self.url = f"/s/{self.couple.pk}/moments/"

    def test_a_win_reaches_the_other_with_easy_replies(self):
        self.ann_web.post(self.url, {"action": "win", "text": "I got the job!"})
        note = SpaceNote.objects.get()
        self.assertNotIn("job", note.body)  # Encrypted.
        told = Notification.objects.get()
        self.assertEqual((told.user, told.kind), (self.ben, "win_shared"))
        self.assertNotContains(self.ann_web.get(self.url), "Tell me everything!")  # Not on your own.
        page = self.ben_web.get(self.url)
        self.assertContains(page, "I got the job!")
        self.assertContains(page, "Tell me everything!")
        self.assertIsNotNone(Notification.objects.get().read_at)
        self.ben_web.post(self.url, {"action": "reply", "id": note.pk, "quick": "So proud of you!"})
        self.assertContains(self.ann_web.get(self.url), "So proud of you!")
        self.assertTrue(Notification.objects.filter(user=self.ann, kind="note_answered").exists())

    def test_you_cant_reply_to_your_own_or_touch_another_spaces(self):
        note = notes.send(self.ann, self.couple, "thanks", "Thank you for the ride")
        with self.assertRaises(notes.NoteError):
            notes.reply(self.ann, self.couple, note.pk, "hi")
        other, (cy, _) = make_couple("cy@example.com", "di@example.com")
        with self.assertRaises(notes.NoteError):
            notes.reply(cy, other, note.pk, "hi")
        self.assertFalse(notes.delete(cy, other, note.pk))
        outsider = Client()
        outsider.force_login(cy)
        self.assertEqual(outsider.get(self.url).status_code, 404)

    def test_limits(self):
        for text in ("", "   ", "x" * 281):
            with self.assertRaises(notes.NoteError):
                notes.send(self.ann, self.couple, "win", text)
        for n in range(notes.A_DAY):
            notes.send(self.ann, self.couple, "win", f"Win {n}")
        with self.assertRaises(notes.NoteError):
            notes.send(self.ann, self.couple, "win", "One more")

    def test_notes_go_after_a_week_unless_both_save(self):
        now = timezone.now()
        read = notes.send(self.ann, self.couple, "win", "Read")
        notes.shown(self.ben, self.couple, now)
        unread = notes.send(self.ann, self.couple, "win", "Unread")
        for user in (self.ann, self.ben):
            history.set_saving(user, self.couple, True)
        kept = notes.send(self.ann, self.couple, "win", "Kept")
        SpaceNote.objects.filter(pk=kept.pk).update(seen_at=now)
        notes.expire(now + datetime.timedelta(days=6))
        self.assertEqual(SpaceNote.objects.count(), 3)
        notes.expire(now + datetime.timedelta(days=8))
        self.assertEqual(set(SpaceNote.objects.values_list("pk", flat=True)), {unread.pk, kept.pk})
        self.assertFalse(SpaceNote.objects.filter(pk=read.pk).exists())
        notes.expire(now + datetime.timedelta(days=31))
        self.assertEqual(list(SpaceNote.objects.values_list("pk", flat=True)), [kept.pk])

    def test_dates_count_down_and_either_removes_them(self):
        soon = timezone.now().date() + datetime.timedelta(days=12)
        self.ann_web.post(self.url, {"action": "add_date", "name": "Next time we're together", "date": soon.isoformat()})
        self.assertNotIn("together", SpaceDate.objects.get().name)
        self.assertContains(self.ben_web.get(self.url), "Next time we&#x27;re together")
        self.ben_web.post(self.url, {"action": "remove_date", "id": SpaceDate.objects.get().pk})
        self.assertFalse(SpaceDate.objects.exists())
        for name, day in (("", "2026-01-01"), ("x" * 41, "2026-01-01"), ("Ok", "nonsense"), ("Ok", "0001-01-01")):
            with self.assertRaises(moments.MomentError):
                moments.add_date(self.ann, self.couple, name, day, False)

    def test_a_saved_answer_from_a_month_ago_comes_back(self):
        record = AnswerRecord.objects.create(couple=self.couple, card="q:1", question=crypto.encrypt("Best meal?"),
                                             level="sweet")
        SavedAnswer.objects.create(record=record, author=self.ann, body=crypto.encrypt("Amala"))
        self.assertIsNone(moments.look_back(self.ann, self.couple, timezone.now()))
        AnswerRecord.objects.update(revealed_at=timezone.now() - datetime.timedelta(days=31))
        self.assertContains(self.ben_web.get(self.url), "About a month ago")
        self.assertContains(self.ben_web.get(self.url), "Amala")

    def test_the_export_has_your_notes_not_theirs(self):
        notes.send(self.ann, self.couple, "win", "Mine")
        notes.send(self.ben, self.couple, "win", "Theirs")
        moments.add_date(self.ben, self.couple, "The day we met", "2024-05-01", True)
        space = export_for(self.ann)["spaces"][0]
        self.assertEqual([n["you_wrote"] for n in space["your_notes"]], ["Mine"])
        self.assertEqual(space["dates"][0]["name"], "The day we met")
