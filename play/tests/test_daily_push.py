"""Daily Question pushes (checkpoint 5; docs/DAILY_QUESTION_PLAN.md §5, §5.1).

- At most 2 Daily Question pushes per person per day across all their
  spaces, counted in the person's own time zone. Anything over the cap is
  in-app only.
- "Your turn": sent at once when the partner answers, between 08:00 and
  22:00 in the recipient's time zone; otherwise held and sent at 08:00 by
  the hourly job, or dropped if they've answered by then.
- "Today's question is ready": at the person's chosen hour (default
  19:00), by the hourly job, one push for all their spaces with a question
  still to answer. More than 3 hours late: skipped. Never sent twice.
- A person's zone is their own, else the space's. Pushes never hold
  names, questions or answers. Each person can turn them off and pick the
  hour.
- /internal/daily/ runs the job with the purge token; GitHub calls it
  hourly."""

import datetime
import json
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from accounts.export import export_for
from chat.tests import make_couple, with_chat_key
from couples import services as couples
from couples.models import Couple
from game.audience import FRIENDS_OK
from game.levels import SWEET
from game.models import DAILY, Question
from notifications import services as notifications
from play import daily, daily_push, days
from play.models import DailyAnswer, DailyHeldTurn, DailyPush

LAGOS = ZoneInfo("Africa/Lagos")
TOKEN = "t" * 43
URL = "/internal/daily/"
SECRET = "Ann's private words 4f0c"


def lagos(*parts):
    return datetime.datetime(*parts, tzinfo=LAGOS)


def make_user(email, name=""):
    return get_user_model().objects.create_user(email=email, password="a-long-passphrase-1", display_name=name)


def space(a, b, zone="Africa/Lagos", kind="couple"):
    created = couples.create_space(a, kind) if kind != "couple" else couples.create_couple(a)
    couples.redeem_invitation(b, couples.create_invitation(a, created))
    Couple.objects.filter(pk=created.pk).update(day_zone=zone)
    created.refresh_from_db()
    return created


@with_chat_key
class Setup(TestCase):
    def setUp(self):
        cache.clear()
        Question.objects.filter(mode=DAILY).delete()
        for n in range(5):
            Question.objects.create(text=f"Daily {n}?", mode=DAILY, depth=1, level=SWEET, audience=FRIENDS_OK,
                                    stage="any")
        self.ann, self.ben = make_user("ann@example.com", "Ann"), make_user("ben@example.com", "Ben")
        self.couple = space(self.ann, self.ben)
        self.sent = []
        patcher = mock.patch("notifications.push.send_text", side_effect=self.fake_send)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_send(self, user_id, body, url, tag):
        self.sent.append({"user": user_id, "body": body, "url": url, "tag": tag})
        return True  # As if the person has a device with notifications on.

    def sent_to(self, user):
        return [s for s in self.sent if s["user"] == user.pk]

    def answer(self, user, now, couple=None, text="Some words"):
        couple = couple or self.couple
        daily.open_today(couple, now=now)
        with self.captureOnCommitCallbacks(execute=True):
            daily.answer(user, couple, days.day_of(days.space_zone(couple), now), text, now=now)


class YourTurnTests(Setup):
    def test_sent_at_once_in_the_day(self):
        self.answer(self.ann, lagos(2026, 12, 2, 12, 0), text=SECRET)
        [push] = self.sent_to(self.ben)
        self.assertEqual(push["body"], "Your partner answered the Daily Question. Your turn.")
        self.assertEqual(push["url"], f"/s/{self.couple.pk}/daily/")
        self.assertNotIn("Ann", json.dumps(push))
        self.assertNotIn("4f0c", json.dumps(push))
        self.assertEqual(self.sent_to(self.ann), [])

    def test_held_at_night_and_sent_at_8(self):
        self.answer(self.ann, lagos(2026, 12, 2, 23, 0))
        self.assertEqual(self.sent, [])
        self.assertTrue(DailyHeldTurn.objects.filter(user=self.ben).exists())
        daily_push.run_hourly(now=lagos(2026, 12, 3, 7, 23))
        self.assertEqual(self.sent, [])  # Still night.
        daily_push.run_hourly(now=lagos(2026, 12, 3, 8, 23))
        self.assertEqual(len(self.sent_to(self.ben)), 1)
        self.assertFalse(DailyHeldTurn.objects.exists())
        daily_push.run_hourly(now=lagos(2026, 12, 3, 9, 23))  # Not again.
        self.assertEqual(len(self.sent_to(self.ben)), 1)

    def test_dropped_if_they_answered_overnight(self):
        night = lagos(2026, 12, 2, 23, 0)
        self.answer(self.ann, night)
        self.answer(self.ben, night + datetime.timedelta(minutes=30))
        daily_push.run_hourly(now=lagos(2026, 12, 3, 8, 23))
        self.assertEqual(self.sent_to(self.ben), [])
        self.assertFalse(DailyHeldTurn.objects.exists())

    def test_quiet_hours_are_the_recipients(self):
        get_user_model().objects.filter(pk=self.ben.pk).update(time_zone="Asia/Tokyo")  # 8 hours ahead.
        self.answer(self.ann, lagos(2026, 12, 2, 15, 0))  # 23:00 in Tokyo.
        self.assertEqual(self.sent, [])
        daily_push.run_hourly(now=lagos(2026, 12, 3, 0, 23))  # 08:23 in Tokyo.
        self.assertEqual(len(self.sent_to(self.ben)), 1)

    def test_until_a_zone_is_known_the_spaces(self):
        self.assertEqual(self.ben.time_zone, "")
        self.answer(self.ann, lagos(2026, 12, 2, 7, 30))  # 07:30 in Lagos, the space's zone.
        self.assertEqual(self.sent, [])

    def test_not_while_they_are_in_the_space(self):
        with mock.patch("chat.presence.status", return_value={"online": True}):
            self.answer(self.ann, lagos(2026, 12, 2, 12, 0))
        self.assertEqual(self.sent, [])
        self.assertEqual(DailyPush.objects.count(), 0)  # Didn't use up the cap.

    def test_the_second_answer_sends_none(self):
        noon = lagos(2026, 12, 2, 12, 0)
        self.answer(self.ann, noon)
        self.answer(self.ben, noon)
        self.assertEqual(len(self.sent), 1)  # Only Ben's "your turn".

    def test_friends_wording(self):
        cy, dee = make_user("cy@example.com", "Cy"), make_user("dee@example.com")
        friends = space(cy, dee, kind="friends")
        self.answer(cy, lagos(2026, 12, 2, 12, 0), couple=friends)
        self.assertEqual(self.sent_to(dee)[0]["body"], "Your friend answered the Daily Question. Your turn.")

    def test_off_means_none_but_the_in_app_notice_stays(self):
        get_user_model().objects.filter(pk=self.ben.pk).update(daily_push=False)
        self.answer(self.ann, lagos(2026, 12, 2, 12, 0))
        self.assertEqual(self.sent, [])
        self.assertEqual(notifications.unread_count(self.ben, self.couple), 1)


class CapTests(Setup):
    def test_two_a_day_across_all_spaces(self):
        cy, dee = make_user("cy@example.com"), make_user("dee@example.com")
        f1, f2 = space(cy, self.ben, kind="friends"), space(dee, self.ben, kind="friends")
        noon = lagos(2026, 12, 2, 12, 0)
        self.answer(self.ann, noon)
        self.answer(cy, noon, couple=f1)
        self.answer(dee, noon, couple=f2)  # Third: in-app only.
        self.assertEqual(len(self.sent_to(self.ben)), 2)
        self.assertEqual(notifications.unread_count(self.ben), 3)
        daily_push.run_hourly(now=lagos(2026, 12, 2, 19, 23))  # The reminder is over the cap too.
        self.assertEqual(len(self.sent_to(self.ben)), 2)

    def test_the_cap_counts_the_persons_own_day(self):
        get_user_model().objects.filter(pk=self.ben.pk).update(time_zone="America/New_York")
        cy, dee = make_user("cy@example.com"), make_user("dee@example.com")
        f1, f2 = space(cy, self.ben, kind="friends"), space(dee, self.ben, kind="friends")
        # 21:00 in New York on the 2nd, then 09:00 on the 3rd there.
        self.answer(self.ann, datetime.datetime(2026, 12, 3, 2, 0, tzinfo=datetime.timezone.utc))
        self.answer(cy, datetime.datetime(2026, 12, 3, 2, 30, tzinfo=datetime.timezone.utc), couple=f1)
        self.answer(dee, datetime.datetime(2026, 12, 3, 14, 0, tzinfo=datetime.timezone.utc), couple=f2)
        self.assertEqual(len(self.sent_to(self.ben)), 3)  # Two on the 2nd, one on the 3rd.


class ReadyTests(Setup):
    def test_at_the_chosen_hour_once(self):
        daily_push.run_hourly(now=lagos(2026, 12, 2, 18, 23))
        self.assertEqual(self.sent, [])
        daily_push.run_hourly(now=lagos(2026, 12, 2, 19, 23))
        self.assertEqual({s["body"] for s in self.sent}, {"Today's question is ready."})
        self.assertEqual({s["user"] for s in self.sent}, {self.ann.pk, self.ben.pk})
        self.assertEqual(self.sent[0]["url"], f"/s/{self.couple.pk}/daily/")
        daily_push.run_hourly(now=lagos(2026, 12, 2, 20, 23))  # Repeated or late runs send nothing more.
        daily_push.run_hourly(now=lagos(2026, 12, 2, 20, 23))
        self.assertEqual(len(self.sent), 2)

    def test_several_spaces_make_one_push(self):
        cy, dee = make_user("cy@example.com"), make_user("dee@example.com")
        space(cy, self.ann, kind="friends")
        space(dee, self.ann, kind="friends")
        daily_push.run_hourly(now=lagos(2026, 12, 2, 19, 23))
        [push] = self.sent_to(self.ann)
        self.assertEqual(push["body"], "Today's questions are ready in 3 spaces.")
        self.assertEqual(push["url"], "/spaces/")

    def test_spaces_already_answered_dont_count(self):
        self.answer(self.ann, lagos(2026, 12, 2, 12, 0))
        self.sent.clear()
        daily_push.run_hourly(now=lagos(2026, 12, 2, 19, 23))
        self.assertEqual(self.sent_to(self.ann), [])  # Nothing left to answer.
        self.assertEqual(len(self.sent_to(self.ben)), 1)

    def test_more_than_3_hours_late_is_skipped(self):
        daily_push.run_hourly(now=lagos(2026, 12, 2, 22, 1))
        self.assertEqual(self.sent, [])
        daily_push.run_hourly(now=lagos(2026, 12, 2, 21, 59))  # (Out of order, as a late job could be.)
        self.assertEqual(len(self.sent), 2)

    def test_each_persons_hour_and_switch(self):
        get_user_model().objects.filter(pk=self.ann.pk).update(daily_push_hour=9)
        get_user_model().objects.filter(pk=self.ben.pk).update(daily_push=False)
        daily_push.run_hourly(now=lagos(2026, 12, 2, 9, 23))
        self.assertEqual([s["user"] for s in self.sent], [self.ann.pk])

    def test_nobody_to_answer_with_means_no_push(self):
        solo = make_user("solo@example.com")
        couples.create_couple(solo)
        daily_push.run_hourly(now=lagos(2026, 12, 2, 19, 23))
        self.assertEqual(self.sent_to(solo), [])

    def test_no_device_uses_no_cap(self):
        with mock.patch("notifications.push.send_text", return_value=False):
            daily_push.run_hourly(now=lagos(2026, 12, 2, 19, 23))
        self.assertFalse(DailyPush.objects.exists())


class JobTests(Setup):
    def test_it_deletes_what_has_run_out(self):
        self.answer(self.ann, lagos(2026, 12, 2, 12, 0))
        daily_push.run_hourly(now=days.closes_at("Africa/Lagos", datetime.date(2026, 12, 2)))
        self.assertFalse(DailyAnswer.objects.exists())

    def test_old_push_records_are_deleted(self):
        daily_push.run_hourly(now=lagos(2026, 12, 2, 19, 23))
        self.assertTrue(DailyPush.objects.exists())
        daily_push.run_hourly(now=lagos(2026, 12, 10, 19, 0))
        self.assertFalse(DailyPush.objects.filter(local_date=datetime.date(2026, 12, 2)).exists())

    def test_pushes_are_in_download_my_data(self):
        daily_push.run_hourly(now=lagos(2026, 12, 2, 19, 23))
        data = export_for(self.ann)
        self.assertEqual([p["kind"] for p in data["daily_question_pushes"]], ["ready"])
        self.assertEqual((data["account"]["daily_question_pushes"], data["account"]["daily_question_hour"]),
                         (True, 19))


@override_settings(PURGE_TOKEN=TOKEN)
class TriggerTests(Setup):
    def post(self, token=TOKEN):
        headers = {} if token is None else {"HTTP_AUTHORIZATION": f"Bearer {token}"}
        return Client().post(URL, **headers)

    def test_the_token_runs_it_and_answers_counts_only(self):
        with mock.patch("play.daily_push.run_hourly", return_value={"ready": 2, "your_turn": 0, "dropped": 0,
                                                                     "deleted_answers": 0}) as run:
            response = self.post()
        self.assertEqual(response.status_code, 200)
        run.assert_called_once()
        body = response.json()
        self.assertEqual(body["ready"], 2)
        self.assertIn("late_minutes", body)

    def test_anything_else_is_a_404_and_runs_nothing(self):
        with mock.patch("play.daily_push.run_hourly") as run:
            for token in (None, "wrong", "t" * 42):
                self.assertEqual(self.post(token).status_code, 404)
            self.assertEqual(Client().get(URL, HTTP_AUTHORIZATION=f"Bearer {TOKEN}").status_code, 405)
        run.assert_not_called()

    @override_settings(PURGE_TOKEN="")
    def test_disabled_without_a_token(self):
        self.assertEqual(self.post("").status_code, 404)

    def test_how_late_the_run_is(self):
        self.assertEqual(daily_push.late_minutes(datetime.datetime(2026, 12, 2, 10, 23, tzinfo=datetime.timezone.utc)), 0)
        self.assertEqual(daily_push.late_minutes(datetime.datetime(2026, 12, 2, 10, 50, tzinfo=datetime.timezone.utc)), 27)
        self.assertEqual(daily_push.late_minutes(datetime.datetime(2026, 12, 2, 11, 5, tzinfo=datetime.timezone.utc)), 42)


class WorkflowTests(TestCase):
    def setUp(self):
        self.text = (Path(settings.BASE_DIR) / ".github" / "workflows" / "daily-question.yml").read_text()

    def test_hourly_off_the_hour_and_on_demand(self):
        self.assertIn('cron: "23 * * * *"', self.text)
        self.assertIn("\n  workflow_dispatch:", self.text)

    def test_uses_the_purge_token_and_no_permissions(self):
        self.assertIn("PURGE_TOKEN: ${{ secrets.PURGE_TOKEN }}", self.text)
        self.assertIn("permissions: {}", self.text)
        self.assertNotIn("uses:", self.text)
        self.assertIn("/internal/daily/", self.text)
        self.assertIn("--fail-with-body", self.text)


class SettingsTests(Setup):
    def test_the_switch_and_hour_in_settings(self):
        client = Client()
        client.force_login(self.ann)
        html = " ".join(client.get(f"/s/{self.couple.pk}/settings/").content.decode().split())
        self.assertIn('id="daily-push"', html)
        self.assertIn('<option value="19" selected>19:00</option>', html)
        response = client.post("/accounts/daily-push/", {"daily_push": "", "hour": "8",
                                                          "next": f"/s/{self.couple.pk}/settings/"})
        self.assertRedirects(response, f"/s/{self.couple.pk}/settings/", fetch_redirect_response=False)
        self.ann.refresh_from_db()
        self.assertEqual((self.ann.daily_push, self.ann.daily_push_hour), (False, 8))

    def test_hours_outside_8_to_21_are_refused(self):
        client = Client()
        client.force_login(self.ann)
        for hour in ("7", "22", "x", ""):
            client.post("/accounts/daily-push/", {"daily_push": "on", "hour": hour})
            self.ann.refresh_from_db()
            self.assertEqual(self.ann.daily_push_hour, 19, hour)
