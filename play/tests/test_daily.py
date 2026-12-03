"""The Daily Question: answer, reveal, react, and its page (checkpoint 3;
docs/DAILY_QUESTION_PLAN.md §2, §3, §4.1, §7).

- Before both have answered, the partner's answer is in no channel: the
  API, the page's HTML, the live socket, notifications, Download my data.
- A lone answer is deleted unseen when the question closes; a revealed
  day stays 24 hours after the reveal or until the question closes,
  whichever is later, then its answers go.
- Answering twice, or after the question closes, is refused cleanly.
- A reaction is one tap, one per person per answer, and changeable.
- Friends spaces only ever get friend-safe questions; every space gets
  Sweet ones; no repeats until the set runs out; depth unlocks."""

import datetime
import importlib
import json
import random
from unittest import mock

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

import me_nd_you.asgi
from accounts.export import export_for
from chat import crypto
from chat.tests import make_couple, with_chat_key
from couples import services as couples
from couples.models import Couple
from game.audience import COUPLE_ONLY, FRIENDS_OK
from game.levels import SWEET
from game.models import DAILY, Question
from notifications import services as notifications
from notifications.models import Notification
from play import daily, days
from play.models import DailyAnswer, DailyDay, DailyReaction

ZONE = "Africa/Lagos"
SECRET = "Ann's unrevealed answer 7c1f"
BEN_SAYS = "Ben's answer 3e9a"
PASSWORD = "a-long-passphrase-1"


def local(*parts):
    return datetime.datetime(*parts, tzinfo=datetime.timezone(datetime.timedelta(hours=1)))  # Lagos time.


NOON = local(2026, 12, 2, 12, 0)
TODAY = datetime.date(2026, 12, 2)


def question(text, audience=FRIENDS_OK, depth=1, level=SWEET):
    return Question.objects.create(text=text, mode=DAILY, audience=audience, depth=depth, level=level, stage="any")


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def squash(html):
    return " ".join(html.split())


@with_chat_key
class Setup(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        Couple.objects.filter(pk=self.couple.pk).update(day_zone=ZONE)
        self.couple.refresh_from_db()
        # These tests pick from questions of their own, not the owner's packs.
        Question.objects.filter(mode=DAILY).delete()
        self.q = question("What made you smile today?")
        self.api = f"/api/s/{self.couple.pk}/daily/"
        self.page = f"/s/{self.couple.pk}/daily/"

    def day(self, now=NOON):
        return daily.open_today(self.couple, now=now)

    def view(self, user, now=NOON):
        return daily.page_for(user, self.couple, now=now)

    def answer(self, user, text, date=TODAY, now=NOON):
        return daily.answer(user, self.couple, date, text, now=now)


class OpeningTests(Setup):
    def test_opening_the_day_picks_its_question_once(self):
        day = self.day()
        self.assertEqual((day.date, day.question), (TODAY, self.q))
        self.assertEqual(self.day(NOON + datetime.timedelta(hours=3)).pk, day.pk)
        self.assertEqual(DailyDay.objects.count(), 1)

    def test_the_day_follows_the_space_zone(self):
        self.assertEqual(self.day(local(2026, 12, 3, 3, 59)).date, TODAY)
        self.assertEqual(self.day(local(2026, 12, 3, 4, 0)).date, TODAY + datetime.timedelta(days=1))

    def test_today_and_an_open_yesterday_show_newest_first(self):
        self.day(NOON)
        self.answer(self.ann, "Yesterday's")  # Ben hasn't: "Finish yesterday's".
        question("Second?")
        tomorrow_noon = NOON + datetime.timedelta(days=1)
        views = self.view(self.ben, tomorrow_noon)["days"]
        self.assertEqual([v["date"] for v in views], ["2026-12-03", "2026-12-02"])
        self.assertEqual([v["label"] for v in views], ["Today", "Yesterday"])

    def test_a_yesterday_nobody_opened_is_not_made_up(self):
        views = self.view(self.ben, NOON + datetime.timedelta(days=1))["days"]
        self.assertEqual([v["date"] for v in views], ["2026-12-03"])

    def test_no_question_available_means_no_day(self):
        Question.objects.filter(mode=DAILY).delete()
        self.assertIsNone(self.day())
        self.assertEqual(self.view(self.ann)["days"], [])


class HiddenUntilBothTests(Setup):
    """Ann has answered, Ben hasn't: Ann's words reach Ben nowhere."""

    def setUp(self):
        super().setUp()
        self.day()
        with self.captureOnCommitCallbacks(execute=True):
            self.answer(self.ann, SECRET)

    def test_api(self):
        with mock.patch("django.utils.timezone.now", return_value=NOON):
            response = client_for(self.ben).get(self.api)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("7c1f", response.content.decode())
        [view] = response.json()["days"]
        self.assertTrue(view["partner_answered"])
        self.assertFalse(view["revealed"])
        self.assertIsNone(view["my_answer"])
        self.assertNotIn("partner_answer", view)
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_page_html(self):
        with mock.patch("django.utils.timezone.now", return_value=NOON):
            response = client_for(self.ben).get(self.page)
        html = response.content.decode()
        self.assertNotIn("7c1f", html)
        self.assertIn("Ann has answered", squash(html))
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_notifications(self):
        texts = [n["text"] for n in notifications.recent(self.ben, self.couple)]
        self.assertEqual(texts, ["Ann answered the Daily Question. Your turn."])
        for note in Notification.objects.all():
            self.assertNotIn("7c1f", json.dumps([note.kind, note.mode]))
        self.assertFalse(Notification.objects.filter(user=self.ann).exists())

    def test_the_in_app_notices_never_push_by_themselves(self):
        # Daily pushes go through play.daily_push (cap, quiet hours), never
        # the general notification push.
        with mock.patch("notifications.push.notify_user") as push, self.captureOnCommitCallbacks(execute=True):
            self.answer(self.ben, BEN_SAYS)
        push.assert_not_called()

    def test_data_export_has_your_own_answer_only(self):
        self.assertNotIn("7c1f", json.dumps(export_for(self.ben)))
        [entry] = export_for(self.ann)["spaces"][0]["daily_question"]
        self.assertEqual(entry["your_answer"], SECRET)
        self.assertEqual(entry["question"], "What made you smile today?")
        self.assertNotIn("partner_answer", entry)

    def test_the_answer_is_stored_encrypted(self):
        self.assertNotIn("7c1f", DailyAnswer.objects.get().body)

    def test_after_both_answer_each_sees_the_other(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.answer(self.ben, BEN_SAYS)
        for user, theirs in ((self.ben, SECRET), (self.ann, BEN_SAYS)):
            [view] = self.view(user)["days"]
            self.assertTrue(view["revealed"])
            self.assertEqual(view["partner_answer"], theirs)
        with mock.patch("django.utils.timezone.now", return_value=NOON):
            self.assertIn("7c1f", client_for(self.ben).get(self.api).content.decode())
            self.assertIn("7c1f", client_for(self.ben).get(self.page).content.decode())
        self.assertEqual(export_for(self.ben)["spaces"][0]["daily_question"][0]["partner_answer"], SECRET)
        self.assertEqual([n["text"] for n in notifications.recent(self.ann, self.couple)],
                         ["Your Daily Question answers are revealed"])

    def test_opening_the_page_reads_the_notice(self):
        with mock.patch("django.utils.timezone.now", return_value=NOON):
            client_for(self.ben).get(self.page)
        self.assertEqual(notifications.unread_count(self.ben, self.couple), 0)

    def test_outsiders_get_nothing(self):
        cy = get_user_model().objects.create_user(email="cy@example.com", password=PASSWORD)
        self.assertEqual(client_for(cy).get(self.api).status_code, 404)
        self.assertEqual(client_for(cy).get(self.page).status_code, 404)
        self.assertIn(Client().get(self.api).status_code, (401, 403))


@with_chat_key
@override_settings(ALLOWED_HOSTS=["me-nd-you.onrender.com"])
class LiveSocketTests(TransactionTestCase):
    serialized_rollback = True

    def test_the_partners_page_hears_only_that_something_happened(self):
        couple, (ann, ben) = make_couple("ann@example.com", "ben@example.com")
        Couple.objects.filter(pk=couple.pk).update(day_zone=ZONE)
        couple.refresh_from_db()
        question("Live?")
        client = Client()
        client.force_login(ben)
        cookie = f"sessionid={client.cookies['sessionid'].value}".encode()
        now = timezone.now()
        date = days.day_of(ZONE, now)

        async def scenario():
            app = importlib.reload(me_nd_you.asgi).application
            page = WebsocketCommunicator(app, f"/ws/s/{couple.pk}/chat/",
                                         headers=[(b"origin", b"https://me-nd-you.onrender.com"), (b"cookie", cookie)])
            assert (await page.connect())[0]
            while not await page.receive_nothing(timeout=0.3):
                await page.receive_output(timeout=1)
            frames = []

            async def collect():
                while not await page.receive_nothing(timeout=0.5):
                    data = json.loads((await page.receive_output(timeout=1))["text"])
                    if data["type"] not in ("presence", "typing"):
                        frames.append(data)

            await database_sync_to_async(daily.open_today)(couple)
            await database_sync_to_async(daily.answer)(ann, couple, date, SECRET)
            await collect()
            await database_sync_to_async(daily.answer)(ben, couple, date, BEN_SAYS)
            await collect()
            await page.disconnect()
            return frames

        frames = async_to_sync(scenario)()
        self.assertEqual(frames, [{"type": "daily", "event": "answered", "date": date.isoformat()},
                                  {"type": "daily", "event": "revealed", "date": date.isoformat()}])
        self.assertNotIn("7c1f", json.dumps(frames))


class ClosingTests(Setup):
    def test_a_lone_answer_is_deleted_unseen_when_the_question_closes(self):
        self.day()
        self.answer(self.ann, SECRET)
        closes = days.closes_at(ZONE, TODAY)
        daily.expire(now=closes - datetime.timedelta(seconds=1))
        self.assertTrue(DailyAnswer.objects.exists())
        daily.expire(now=closes)
        self.assertFalse(DailyAnswer.objects.exists())
        day = DailyDay.objects.get()  # The day stays, without text, not both answered.
        self.assertIsNone(day.both_answered_at)
        self.assertEqual([v["date"] for v in self.view(self.ben, closes)["days"]], ["2026-12-04"])

    def test_requests_delete_it_too(self):
        self.day()
        self.answer(self.ann, SECRET)
        with mock.patch("django.utils.timezone.now", return_value=days.closes_at(ZONE, TODAY)):
            client_for(self.ben).get(self.api)
        self.assertFalse(DailyAnswer.objects.exists())

    def test_a_revealed_day_stays_until_the_question_closes_if_that_is_later(self):
        self.day()
        self.answer(self.ann, "A")
        self.answer(self.ben, "B")  # Revealed at noon on day 1; it closes 04:00 on day 3.
        closes = days.closes_at(ZONE, TODAY)
        daily.expire(now=NOON + datetime.timedelta(hours=30))
        self.assertEqual(DailyAnswer.objects.count(), 2)
        self.assertEqual(self.view(self.ann, closes - datetime.timedelta(minutes=1))["days"][-1]["date"], "2026-12-02")
        daily.expire(now=closes)
        self.assertFalse(DailyAnswer.objects.exists())

    def test_a_late_reveal_stays_24_hours(self):
        self.day()
        self.answer(self.ann, "A")
        late = days.closes_at(ZONE, TODAY) - datetime.timedelta(minutes=5)
        self.answer(self.ben, "B", now=late)
        daily.expire(now=late + datetime.timedelta(hours=23))
        [revealed] = [v for v in self.view(self.ann, late + datetime.timedelta(hours=23))["days"]
                      if v["date"] == "2026-12-02"]
        self.assertTrue(revealed["revealed"])
        self.assertEqual(revealed["disappears_at"], (late + datetime.timedelta(hours=24)).isoformat())
        daily.expire(now=late + datetime.timedelta(hours=24))
        self.assertFalse(DailyAnswer.objects.exists())

    def test_reactions_go_with_the_answers(self):
        self.day()
        self.answer(self.ann, "A")
        self.answer(self.ben, "B")
        daily.react(self.ann, self.couple, TODAY, "😍", now=NOON)
        daily.expire(now=days.closes_at(ZONE, TODAY))
        self.assertFalse(DailyReaction.objects.exists())


class RefusalTests(Setup):
    def setUp(self):
        super().setUp()
        self.day()

    def post(self, user, data, now=NOON):
        with mock.patch("django.utils.timezone.now", return_value=now):
            return client_for(user).post(f"{self.api}answer/", data, content_type="application/json")

    def test_answering_twice_is_refused(self):
        self.assertEqual(self.post(self.ann, {"date": "2026-12-02", "text": "First"}).status_code, 200)
        response = self.post(self.ann, {"date": "2026-12-02", "text": "Second"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "You've already answered this one.")
        self.assertEqual(crypto.decrypt(DailyAnswer.objects.get().body), "First")

    def test_answering_after_the_question_closes_is_refused(self):
        closes = days.closes_at(ZONE, TODAY)
        response = self.post(self.ann, {"date": "2026-12-02", "text": "Too late"}, now=closes)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "This question has closed.")
        self.assertFalse(DailyAnswer.objects.exists())

    def test_a_day_that_is_not_open_is_refused(self):
        for date in ("2026-12-01", "2026-12-03", "1999-01-01"):  # Never opened, not yet, long gone.
            with self.subTest(date):
                response = self.post(self.ann, {"date": date, "text": "Hi"})
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json()["detail"], "That question isn't open.")
        self.assertFalse(DailyAnswer.objects.exists())

    def test_bad_input_is_refused(self):
        for data in ({"date": "2026-12-02", "text": "   "}, {"date": "2026-12-02", "text": "x" * 1001},
                     {"date": "2026-12-02", "text": 5}, {"date": "yesterday", "text": "Hi"}, {"text": "Hi"}):
            with self.subTest(data):
                self.assertEqual(self.post(self.ann, data).status_code, 400)
        self.assertFalse(DailyAnswer.objects.exists())

    def test_the_page_form_says_so_too(self):
        client = client_for(self.ann)
        with mock.patch("django.utils.timezone.now", return_value=NOON):
            client.post(self.page, {"action": "answer", "date": "2026-12-02", "text": "First"})
            response = client.post(self.page, {"action": "answer", "date": "2026-12-02", "text": "Again"},
                                   follow=True)
        self.assertContains(response, "You&#x27;ve already answered this one.")
        self.assertEqual(DailyAnswer.objects.count(), 1)

    def test_csrf_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.ann)
        with mock.patch("django.utils.timezone.now", return_value=NOON):
            response = client.post(f"{self.api}answer/", {"date": "2026-12-02", "text": "Hi"},
                                   content_type="application/json")
        self.assertEqual(response.status_code, 403)


class ReactionTests(Setup):
    def setUp(self):
        super().setUp()
        self.day()
        self.answer(self.ann, "A")

    def react(self, user, emoji):
        with mock.patch("django.utils.timezone.now", return_value=NOON):
            return client_for(user).post(f"{self.api}react/", {"date": "2026-12-02", "emoji": emoji},
                                         content_type="application/json")

    def test_not_before_the_reveal(self):
        response = self.react(self.ben, "😍")  # Only Ann has answered.
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "You can react once you've both answered.")

    def test_one_tap_one_each_and_changeable(self):
        self.answer(self.ben, "B")
        self.assertEqual(self.react(self.ben, "😍").status_code, 200)
        reaction = DailyReaction.objects.get()
        self.assertEqual((reaction.user, reaction.answer.author, reaction.emoji), (self.ben, self.ann, "😍"))
        self.react(self.ben, "🔥")  # Changed, still one.
        self.assertEqual(list(DailyReaction.objects.values_list("emoji", flat=True)), ["🔥"])
        self.react(self.ann, "😂")  # Ann's, on Ben's answer.
        self.assertEqual(DailyReaction.objects.count(), 2)
        [ann_view] = self.view(self.ann)["days"]
        self.assertEqual((ann_view["my_reaction"], ann_view["partner_reaction"]), ("😂", "🔥"))
        self.react(self.ben, "🔥")  # The same tap again takes it back.
        self.assertEqual(list(DailyReaction.objects.values_list("emoji", flat=True)), ["😂"])

    def test_only_a_single_emoji(self):
        self.answer(self.ben, "B")
        for bad in ("lol", "😍😍", "", 5):
            with self.subTest(bad):
                self.assertEqual(self.react(self.ben, bad).status_code, 400)
        self.assertFalse(DailyReaction.objects.exists())

    def test_the_page_offers_one_tap_buttons(self):
        self.answer(self.ben, "B")
        client = client_for(self.ben)
        with mock.patch("django.utils.timezone.now", return_value=NOON):
            html = client.get(self.page).content.decode()
            for emoji in daily.REACTIONS:  # The same quick row as the chat.
                self.assertIn(f'name="emoji" value="{emoji}"', html)
            client.post(self.page, {"action": "react", "date": "2026-12-02", "emoji": "😂"})
            self.assertIn('value="😂" aria-pressed="true"', client.get(self.page).content.decode())
        self.assertEqual(DailyReaction.objects.get().emoji, "😂")


class ContentTests(Setup):
    def open_days(self, space, count):
        start = NOON
        return [daily.open_today(space, now=start + datetime.timedelta(days=n)) for n in range(count)]

    def test_friends_spaces_only_ever_get_friend_safe_questions(self):
        for n in range(6):
            question(f"Romantic {n}?", audience=COUPLE_ONLY)
        friends, _ = make_couple("cy@example.com", "dee@example.com")
        Couple.objects.filter(pk=friends.pk).update(kind="friends", day_zone=ZONE)
        friends.refresh_from_db()
        opened = self.open_days(friends, 10)
        self.assertTrue(all(day.question.audience == FRIENDS_OK for day in opened))

    def test_with_no_friend_safe_question_a_friends_space_gets_none(self):
        Question.objects.filter(mode=DAILY).update(audience=COUPLE_ONLY)
        friends, _ = make_couple("cy@example.com", "dee@example.com")
        Couple.objects.filter(pk=friends.pk).update(kind="friends", day_zone=ZONE)
        friends.refresh_from_db()
        self.assertIsNone(daily.open_today(friends, now=NOON))

    def test_a_friends_space_never_sees_a_couple_only_day(self):
        # Even a day that somehow holds one (a space can't change kind; belt and braces).
        day = self.day()
        Question.objects.filter(pk=self.q.pk).update(audience=COUPLE_ONLY)
        Couple.objects.filter(pk=self.couple.pk).update(kind="friends")
        self.couple.refresh_from_db()
        self.assertEqual(self.view(self.ann)["days"], [])
        with self.assertRaises(daily.NotOpen):
            self.answer(self.ann, "Hi")
        self.assertTrue(DailyDay.objects.filter(pk=day.pk).exists())

    def test_couples_get_both_kinds(self):
        # Only Sweet: a Spicy Daily question can't even be stored (game 0017;
        # game.tests.test_question_packs.GuardTests).
        question("Romantic?", audience=COUPLE_ONLY)
        opened = self.open_days(self.couple, 6)
        self.assertIn("Romantic?", {day.question.text for day in opened})

    def test_no_repeats_until_the_set_runs_out(self):
        question("Two?")
        question("Three?")
        opened = self.open_days(self.couple, 4)
        first_three = [day.question.text for day in opened[:3]]
        self.assertEqual(len(set(first_three)), 3)
        self.assertEqual(opened[3].question.text, first_three[0])  # Then the one used longest ago.

    @override_settings(DAILY_DEPTH_UNLOCK=(2, 2))
    def test_depth_unlocks_after_days_both_answered(self):
        for n in range(4):
            question(f"Light {n}?")
        question("Personal?", depth=2)
        question("Deep?", depth=3)
        self.assertEqual(daily.unlocked_depth(self.couple), 1)
        for n in range(2):
            day = daily.open_today(self.couple, now=NOON + datetime.timedelta(days=n))
            DailyDay.objects.filter(pk=day.pk).update(both_answered_at=NOON)
        self.assertEqual(daily.unlocked_depth(self.couple), 2)
        with mock.patch.object(daily, "_rng", random.Random(1)):
            texts = [d.question.text for d in self.open_days_from(5, 6)]
        self.assertIn("Personal?", texts)
        self.assertNotIn("Deep?", texts)

    def open_days_from(self, start, count):
        return [daily.open_today(self.couple, now=NOON + datetime.timedelta(days=start + n)) for n in range(count)]

    def test_only_unlocked_depths_are_picked(self):
        question("Deep?", depth=3)
        opened = self.open_days(self.couple, 3)
        self.assertNotIn("Deep?", {day.question.text for day in opened})


class PageTests(Setup):
    def test_the_space_page_links_to_it(self):
        self.assertIn(f'href="{self.page}"', client_for(self.ann).get(f"/s/{self.couple.pk}/").content.decode())

    def test_the_page_asks_and_explains(self):
        with mock.patch("django.utils.timezone.now", return_value=NOON):
            html = squash(client_for(self.ann).get(self.page).content.decode())
        self.assertIn("What made you smile today?", html)
        self.assertIn('name="text"', html)
        self.assertIn("Your answer stays hidden until Ben answers too.", html)
        self.assertIn("starts at 4am Lagos time", html)

    def test_after_the_reveal_it_says_when_they_disappear(self):
        self.day()
        self.answer(self.ann, "A")
        self.answer(self.ben, "B")
        with mock.patch("django.utils.timezone.now", return_value=NOON):
            html = squash(client_for(self.ann).get(self.page).content.decode())
        self.assertIn("These answers disappear", html)

    def test_a_friends_space_says_friend(self):
        friends, (cy, dee) = make_couple("cy@example.com", "dee@example.com")
        Couple.objects.filter(pk=friends.pk).update(kind="friends", day_zone=ZONE)
        dee.display_name = ""
        dee.save()
        with mock.patch("django.utils.timezone.now", return_value=NOON):
            html = squash(client_for(cy).get(f"/s/{friends.pk}/daily/").content.decode())
        self.assertIn("Your answer stays hidden until your friend answers too.", html)
