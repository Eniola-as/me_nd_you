"""Download my data: a JSON file with the account, consents, the couple's
custom questions (yours marked where known), your own chat messages
(decrypted) and your own reactions. Needs the password; 3 per hour per
account; also covers a space that closed within the last 30 days."""

import json
import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase
from django.utils import timezone

from accounts.consents import CONSENT_KINDS
from accounts.export import export_for
from chat import services as chat
from chat.tests import make_couple, with_chat_key
from couples import services as couples
from couples.models import Couple
from game.models import CustomQuestion
from play import modes
from play.services import apply_action, room_for

PASSWORD = "a-long-passphrase-1"
URL = "/accounts/profile/download/"


@with_chat_key
class DataExportTests(TestCase):
    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.client.force_login(self.ann)

    def download(self, password=PASSWORD, client=None):
        return (client or self.client).post(URL, {"password": password})

    def data(self, response=None):
        response = response or self.download()
        self.assertEqual(response.status_code, 200, response.content[:300])
        return json.loads(b"".join(response.streaming_content) if response.streaming else response.content)

    def say(self, user, text):
        return chat.send(user, self.couple.id, text, str(uuid.uuid4()))

    def test_each_space_has_its_kind_your_settings_and_how_far_you_have_read(self):
        from couples.models import Membership

        message = self.say(self.ben, "Hi")
        chat.mark_read(self.ann, self.couple.pk, message.pk)
        Membership.objects.filter(user=self.ann).update(save_answers=True)
        self.client.get(f"/s/{self.couple.pk}/")  # Opens it.
        space = self.data()["spaces"][0]
        self.assertEqual(space["kind"], "couple")
        self.assertEqual(space["your_comfort_level"], "spicy")
        self.assertIs(space["your_save_answers_choice"], True)
        self.assertEqual(space["your_chat_read_up_to"], message.pk)
        self.assertIsNotNone(space["you_last_opened_at"])
        self.assertIn("you_last_seen_at", space)

    def test_the_settings_page_describes_everything_in_the_file(self):
        # One phrase in the "Download my data" description for each part of the file.
        described = {
            "account": "your account (email, name, time zone, Daily Question reminder settings and dates)",
            "consents": "the consents you gave",
            "daily_question_pushes": "when Daily Question notifications were sent to you (kept a week)",
            "activity_days": "the days you used the app (kept 35 days)",
            "screens_and_buttons": "the screens and buttons you used (kept 30 days)",
            "shared_drawings": "drawings you shared by link",
            "notifications": "your notifications", "push_devices": "the devices you turned them on for",
            "kind": "its kind", "day_time_zone": "the time zone its day follows", "you_joined_at": "when you joined", "you_last_opened_at": "last opened it",
            "you_last_seen_at": "were last seen", "your_comfort_level": "comfort level",
            "your_explicit_questions_choice": "your explicit questions choice",
            "your_save_answers_choice": '"Save our answers" choice', "your_chat_read_up_to": "how far you've read",
            "your_daily_answers_in_who_knows_choice": '"Use my saved Daily answers in Who Knows Who Best" choice',
            "your_stage_and_topics": "what you like to talk about",
            "three_quick_picks": "your three quick picks and the guesses at them",
            "your_notes": "your notes, photos and replies in Moments", "dates": "and its dates",
            "custom_questions": "its custom questions", "game_rooms": "your game progress",
            "saved_answers": "your saved answers",
            "daily_question": "your Daily Question answers (the other person's once you've both answered)",
            "daily_question_days": "the days you both answered it",
            "chat_messages": "your own chat messages",
            "chat_reactions": "and reactions", "closed_at": "A space that has closed is included",
        }
        data = self.data()
        exported = (set(data) - {"about", "exported_at", "policy_version", "spaces"}) | set(data["spaces"][0]) \
            | {"closed_at"}
        exported -= {"status", "created_at", "you_left_at", "deleted_after"}  # The space's own dates and status.
        self.assertEqual(exported, set(described))  # A new part of the file needs describing first.
        html = " ".join(self.client.get(f"/s/{self.couple.pk}/settings/").content.decode().split())
        html = html.replace("&quot;", '"').replace("&#x27;", "'")
        for part, phrase in described.items():
            with self.subTest(part):
                self.assertIn(phrase, html)

    def test_the_profile_offers_the_download_behind_a_password(self):
        html = self.client.get("/settings/", follow=True).content.decode()  # Part of Settings (the space's).
        self.assertIn(f'action="{URL}"', html)
        self.assertIn('type="password"', html)
        self.assertIn("Download my data", html)

    def test_it_is_a_private_json_attachment(self):
        response = self.download()
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertRegex(response["Content-Disposition"], r'^attachment; filename="me-and-you-data-\d{4}-\d{2}-\d{2}\.json"$')
        self.assertIn("no-store", response["Cache-Control"])

    def test_only_post_and_only_signed_in(self):
        self.assertEqual(self.client.get(URL).status_code, 405)
        response = Client().post(URL, {"password": PASSWORD})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/accounts/login/"))

    def test_a_wrong_password_gives_no_file(self):
        response = self.download("not-my-password")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("attachment", response.get("Content-Disposition", ""))
        self.assertContains(response, "That password isn&#x27;t right.")
        self.assertNotContains(response, "chat_messages")  # The page, and nothing of the file.

    def test_the_account_and_consents_are_included(self):
        data = self.data()
        self.assertEqual(data["account"]["email"], "ann@example.com")
        self.assertEqual(data["account"]["display_name"], "Ann")
        self.assertIn("joined_at", data["account"])
        self.assertEqual(sorted(c["kind"] for c in data["consents"]), sorted(CONSENT_KINDS))
        self.assertTrue(all(c["given_at"] and c["policy_version"] for c in data["consents"]))
        self.assertNotIn("password", json.dumps(data["account"]))

    def test_your_notifications_and_push_devices_are_included_without_content(self):
        from notifications.models import PushSubscription

        self.say(self.ben, "A private message for Ann")
        PushSubscription.objects.create(
            user=self.ann, endpoint="https://fcm.googleapis.com/fcm/send/device-1", p256dh="k", auth="a"
        )
        data = self.data()
        self.assertEqual([n["kind"] for n in data["notifications"]], ["chat_message"])
        self.assertEqual(data["push_devices"], [{"push_service": "fcm.googleapis.com",
                                                 "turned_on_at": data["push_devices"][0]["turned_on_at"]}])
        self.assertNotIn("A private message", json.dumps(data["notifications"]))
        self.assertNotIn("device-1", json.dumps(data))

    def test_custom_questions_are_marked_yours_where_known(self):
        CustomQuestion.objects.create(space=self.couple, text="Mine?", mode="questions", author=self.ann)
        CustomQuestion.objects.create(space=self.couple, text="His?", mode="questions", author=self.ben)
        CustomQuestion.objects.create(space=self.couple, text="Before authors?", mode="questions")
        questions = {q["text"]: q["yours"] for q in self.data()["spaces"][0]["custom_questions"]}
        self.assertEqual(questions, {"Mine?": True, "His?": False, "Before authors?": None})

    def test_game_export_contains_the_viewers_progress_and_private_answer_only(self):
        with self.captureOnCommitCallbacks(execute=True):
            modes.start(self.ann, self.couple, "spicy")
        room = room_for(self.ann, self.couple, "answer_reveal", "spicy")
        with self.captureOnCommitCallbacks(execute=True):
            apply_action(
                self.ann, room.pk, "answer", room.version, str(uuid.uuid4()),
                {"card": room.state["current"]["key"], "text": "Ann's private answer"},
            )

        data = self.data()
        game_room = data["spaces"][0]["game_rooms"][0]
        self.assertEqual((game_room["game"], game_room["mode"], game_room["status"]),
                         ("answer_reveal", "spicy", "active"))
        self.assertEqual(game_room["state"]["my_answer"], "Ann's private answer")
        self.assertIsNone(game_room["state"]["partner_answer"])
        self.assertNotIn("Ann's private answer", json.dumps(export_for(self.ben)))

    def test_only_your_own_messages_and_reactions_decrypted(self):
        mine = self.say(self.ann, "Ann's secret")
        theirs = self.say(self.ben, "Ben's secret")
        chat.react(self.ann, self.couple.id, theirs.id, "❤️")
        chat.react(self.ben, self.couple.id, mine.id, "😂")
        raw = self.download().content.decode()
        data = json.loads(raw)
        space = data["spaces"][0]
        self.assertEqual([m["text"] for m in space["chat_messages"]], ["Ann's secret"])
        self.assertEqual([r["emoji"] for r in space["chat_reactions"]], ["❤️"])
        for leaked in ["Ben's secret", "ben@example.com", "😂", mine.body]:
            self.assertNotIn(leaked, raw)

    def test_a_space_closed_within_30_days_is_included_and_older_ones_are_not(self):
        self.say(self.ann, "Before closing")
        with self.captureOnCommitCallbacks(execute=True):
            couples.close_couple(self.ben, self.couple)
        space = self.data()["spaces"][0]
        self.assertEqual(space["status"], "closed")
        self.assertEqual([m["text"] for m in space["chat_messages"]], ["Before closing"])
        self.assertIn("deleted_after", space)
        Couple.objects.filter(pk=self.couple.pk).update(closed_at=timezone.now() - timedelta(days=31))
        self.assertEqual(self.data()["spaces"], [])

    def test_three_downloads_an_hour_per_account(self):
        for _ in range(2):
            self.data()
        self.download("wrong")  # Failed attempts count too.
        self.assertEqual(self.download().status_code, 429)
        # Per account, not per address: another browser doesn't reset it...
        other = Client(REMOTE_ADDR="10.0.0.9")
        other.force_login(self.ann)
        self.assertEqual(self.download(client=other).status_code, 429)
        # ...and another account isn't affected.
        ben = Client()
        ben.force_login(self.ben)
        self.data(self.download(client=ben))


class CustomQuestionAuthorTests(TestCase):
    def test_new_custom_questions_record_who_wrote_them(self):
        cache.clear()
        ann = get_user_model().objects.create_user(email="ann@example.com", password=PASSWORD)
        space = couples.create_couple(ann)
        client = Client()
        client.force_login(ann)
        response = client.post(f"/api/s/{space.pk}/custom-questions/", {"mode": "questions", "text": "Who wrote me?"},
                               content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(CustomQuestion.objects.get().author, ann)

    def test_the_admin_list_still_hides_the_author_and_text(self):
        # The admin shows counts and ids only (game/tests/test_admin_privacy.py).
        from game.admin import CustomQuestionAdmin

        self.assertNotIn("author", CustomQuestionAdmin.list_display)
