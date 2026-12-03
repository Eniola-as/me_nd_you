"""The kind streak (checkpoint 6; docs/DAILY_QUESTION_PLAN.md §6).

- Days connected: the number of space days on which both answered. It only
  goes up: never reset, no "current streak" that can break, unaffected by
  answers being deleted, saved days being deleted or a question removed.
- Weekly rhythm: "4 of the last 7 days", shown as 7 dots.
- No loss or guilt wording, and neither count is ever pushed or notified.
- Per space; in Download my data (dates and the count, no answers)."""

import datetime
import re
from unittest import mock

from django.test import Client, TestCase
from django.utils.html import strip_tags

from accounts.export import export_for
from chat.tests import make_couple, with_chat_key
from couples.models import Couple
from game.audience import FRIENDS_OK
from game.levels import SWEET
from game.models import DAILY, Question
from notifications.models import Notification
from play import daily, days, history
from play.models import AnswerRecord, DailyDay

ZONE = "Africa/Lagos"
START = datetime.datetime(2026, 12, 1, 11, 0, tzinfo=datetime.timezone.utc)  # Noon in Lagos.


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
        for n in range(30):
            Question.objects.create(text=f"Daily {n}?", mode=DAILY, depth=1, level=SWEET, audience=FRIENDS_OK,
                                    stage="any")

    def at(self, n):
        return START + datetime.timedelta(days=n)

    def both(self, n, couple=None):
        """Both answer on day n (counted from 1 December)."""
        couple = couple or self.couple
        now = self.at(n)
        daily.open_today(couple, now=now)
        date = days.day_of(days.space_zone(couple), now)
        for user in [m.user for m in couple.memberships.all()]:
            daily.answer(user, couple, date, "Words", now=now)

    def only_ann(self, n):
        now = self.at(n)
        daily.open_today(self.couple, now=now)
        daily.answer(self.ann, self.couple, days.day_of(ZONE, now), "Words", now=now)

    def rhythm(self, n):
        return daily.rhythm(self.couple, now=self.at(n))


class CountTests(Setup):
    def test_counts_days_both_answered(self):
        self.both(0)
        self.only_ann(1)  # Not both: not counted, and nothing is lost.
        self.both(2)
        self.assertEqual(self.rhythm(2)["days_connected"], 2)

    def test_it_only_goes_up(self):
        self.both(0)
        self.both(1)
        history.set_saving(self.ann, self.couple, True)
        history.set_saving(self.ben, self.couple, True)
        self.both(2)
        daily.expire(now=self.at(10))  # Every answer deleted.
        history.delete_all(self.ann, self.couple)  # Saved days deleted.
        Question.objects.filter(mode=DAILY).delete()  # Questions removed.
        self.assertFalse(AnswerRecord.objects.exists())
        self.assertEqual(self.rhythm(10)["days_connected"], 3)

    def test_a_gap_breaks_nothing(self):
        self.both(0)
        self.both(1)
        self.both(9)  # A week off in between.
        self.assertEqual(self.rhythm(9)["days_connected"], 3)

    def test_each_space_counts_its_own(self):
        other, (cy, dee) = make_couple("cy@example.com", "dee@example.com")
        Couple.objects.filter(pk=other.pk).update(day_zone=ZONE, kind="friends")
        other.refresh_from_db()
        self.both(0)
        self.both(0, couple=other)
        self.both(1, couple=other)
        self.assertEqual(self.rhythm(1)["days_connected"], 1)
        self.assertEqual(daily.rhythm(other, now=self.at(1))["days_connected"], 2)


class WeekTests(Setup):
    def test_the_last_7_space_days_as_dots(self):
        for n in (0, 2, 3, 6):
            self.both(n)
        self.only_ann(5)
        self.both(8)  # Days 2..8 are the last 7 on day 8.
        week = self.rhythm(8)["week"]
        self.assertEqual([d["date"] for d in week], [f"2026-12-{d:02d}" for d in range(3, 10)])
        self.assertEqual([d["both"] for d in week], [True, True, False, False, True, False, True])
        self.assertEqual(self.rhythm(8)["week_count"], 4)
        self.assertTrue(week[-1]["today"])

    def test_today_not_answered_yet_is_just_not_counted(self):
        self.both(0)
        week = self.rhythm(1)["week"]
        self.assertEqual((week[-1]["both"], week[-1]["today"]), (False, True))
        self.assertEqual(self.rhythm(1)["week_count"], 1)


class PageTests(Setup):
    def page_text(self, n):
        with mock.patch("django.utils.timezone.now", return_value=self.at(n)):
            html = client_for(self.ann).get(f"/s/{self.couple.pk}/daily/").content.decode()
        # What a person sees: the page's card, without its scripts and styles.
        main = html[html.index("<main"):html.index("</main>")]
        main = re.sub(r"<(script|style)\b.*?</\1>", " ", main, flags=re.S)
        return html, " ".join(strip_tags(main).split())

    def test_shown_on_the_daily_page(self):
        self.both(0)
        self.both(1)
        html, text = self.page_text(1)
        self.assertIn("Days connected: 2", text)
        self.assertIn("2 of the last 7 days", text)
        self.assertEqual(len(re.findall(r'class="rhythm-dot[ "]', html)), 7)
        self.assertIn('aria-label="2 of the last 7 days"', html)

    def test_never_loss_or_guilt_wording(self):
        self.both(0)
        _, text = self.page_text(5)  # Days without answering.
        for word in ("streak", "lose", "lost", "break", "broke", "miss", "don't forget", "hurry", "only 1"):
            self.assertNotIn(word, text.lower(), word)

    def test_in_the_api_too(self):
        self.both(0)
        with mock.patch("django.utils.timezone.now", return_value=self.at(0)):
            data = client_for(self.ben).get(f"/api/s/{self.couple.pk}/daily/").json()
        self.assertEqual(data["rhythm"]["days_connected"], 1)


class NeverPushedTests(Setup):
    def test_no_notification_or_push_is_about_the_counts(self):
        with mock.patch("notifications.push.send_text") as push, self.captureOnCommitCallbacks(execute=True):
            for n in range(3):
                self.both(n)
        for call in push.call_args_list:
            self.assertNotRegex(call.args[1].lower(), r"days connected|in a row|of the last")
        self.assertEqual(set(Notification.objects.values_list("kind", flat=True)) - {"daily_answered", "daily_revealed"},
                         set())


class ExportTests(Setup):
    def test_dates_and_count_without_answers(self):
        self.both(0)
        self.both(2)
        days_part = export_for(self.ann)["spaces"][0]["daily_question_days"]
        self.assertEqual(days_part, {"days_connected": 2, "both_answered": ["2026-12-01", "2026-12-03"]})
        self.assertEqual(DailyDay.objects.count(), 2)
