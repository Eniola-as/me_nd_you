"""Spaces checkpoint 3, the security core. Every page, API and WebSocket
names the space it acts on (/s/<id>/…, /api/s/<id>/…, /ws/s/<id>/…), and
the server checks membership of that space on every request. Someone who
isn't a member gets exactly the answer a space that doesn't exist, or has
closed, gets: the same status and the same bytes, so space ids can't be
probed.

The spaces: A is Ann and Ben's couple space, B is Cy and Dee's, and F is a
friends space of Ann and Cy, so Ann and Cy each belong to two spaces and
share one."""

import importlib
import json
import re
import uuid
from datetime import timedelta
from pathlib import Path
from unittest import mock

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from accounts.testing import in_a_thread

import me_nd_you.asgi
from accounts.export import export_for
from chat import services as chat
from chat.tests import with_chat_key
from couples import services as couples
from couples.models import FRIENDS, Couple, Invitation, Membership
from game.levels import SPICY, SWEET
from game.models import CustomQuestion
from notifications import services as notifications
from notifications.models import Notification
from play import modes
from play.models import AnswerRecord, CoupleMode, GameRoom

PASSWORD = "a-long-passphrase-1"
PAGES = ["", "us/", "play/?mode=questions", "answers/", "settings/"]
# (method, path under /api/s/<id>/, body)
APIS = [
    ("get", "mode/", None),
    ("post", "mode/", {"action": "start", "mode": "truth"}),
    ("post", "custom-questions/", {"text": "Sneaky?", "mode": "truth"}),  # The mode started just before.
    ("get", "notifications/", None),
]
SPACE_ACTIONS = [
    {"action": "create_invite"},
    {"action": "revoke_invites"},
    {"action": "set_comfort", "level": SWEET},
    {"action": "save_answers_on"},
    {"action": "review_questions"},
    {"action": "leave_couple", "confirm": "yes"},
]


def make_user(email):
    return get_user_model().objects.create_user(email=email, password=PASSWORD,
                                                display_name=email.split("@")[0].title())


def couple_space(first, second):
    space = couples.create_couple(first)
    couples.redeem_invitation(second, couples.create_invitation(first, space))
    space.memberships.update(comfort=SPICY)
    return space


def friends_space(first, second):
    """A friends space, made directly: the app can't create one until
    checkpoint 6."""
    space = Couple.objects.create(kind=FRIENDS)
    for slot, user in enumerate([first, second], 1):
        Membership.objects.create(couple=space, user=user, slot=slot, space_kind=FRIENDS)
    return space


def signed_in(user):
    client = Client()
    client.force_login(user)
    return client


class Spaces:
    """Ann, Ben, Cy and Dee; spaces A, B and F; a closed space and an id
    that was never used."""

    def make_spaces(self):
        cache.clear()
        self.ann, self.ben, self.cy, self.dee = (make_user(f"{n}@example.com") for n in ("ann", "ben", "cy", "dee"))
        self.a = couple_space(self.ann, self.ben)
        self.b = couple_space(self.cy, self.dee)
        self.f = friends_space(self.ann, self.cy)
        eve, fay = make_user("eve@example.com"), make_user("fay@example.com")
        self.closed = couple_space(eve, fay)
        couples.close_couple(eve, self.closed)
        self.missing = uuid.uuid4()
        # Something to find in B, if it leaked.
        self.b_question = CustomQuestion.objects.create(space=self.b, text="B's own question?", mode="questions",
                                                        author=None)
        self.b_record = AnswerRecord.objects.create(couple=self.b, card="q:1", question="x", level=SWEET)
        self.b_note = Notification.objects.create(user=self.cy, couple=self.b, kind=notifications.CHAT)

    def outsiders(self):
        """Ids Ann must not be able to tell apart: B (not hers), a closed
        space, and an id that never existed."""
        return {"other": self.b.pk, "closed": self.closed.pk, "missing": self.missing}


def answer(response):
    return response.status_code, response.get("Content-Type"), response.content


@mock.patch("play.modes.notify")
class PageTests(Spaces, TestCase):
    def setUp(self):
        self.make_spaces()
        self.client = signed_in(self.ann)

    def test_members_open_every_page_of_each_of_their_spaces(self, _):
        for space in (self.a, self.f):
            for page in PAGES:
                with self.subTest(space=space.kind, page=page):
                    response = self.client.get(f"/s/{space.pk}/{page}")
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context["request"].space, space)

    def test_every_page_answers_outsiders_as_a_missing_space(self, _):
        expected = answer(self.client.get(f"/s/{self.missing}/"))
        self.assertEqual(expected[0], 404)
        for page in PAGES:
            for name, space_id in self.outsiders().items():
                for method in ("get", "post"):
                    with self.subTest(page=page, space=name, method=method):
                        response = getattr(self.client, method)(f"/s/{space_id}/{page}")
                        self.assertEqual(answer(response), expected)
        # Not even a well-formed id: the same answer again.
        self.assertEqual(answer(self.client.get("/s/not-a-space/")), expected)

    def test_a_closed_space_is_refused_even_if_its_memberships_were_left_open(self, _):
        # Closing ends both memberships; even a space marked closed without
        # that (say, by hand in the admin) answers the same 404.
        Couple.objects.filter(pk=self.f.pk).update(closed_at=timezone.now())
        expected = answer(self.client.get(f"/s/{self.missing}/"))
        self.assertEqual(answer(self.client.get(f"/s/{self.f.pk}/")), expected)

    def test_opening_a_game_marks_only_that_spaces_notifications_read(self, _):
        for space in (self.a, self.f):
            Notification.objects.create(user=self.ann, couple=space, kind=notifications.ANSWERED, mode="questions")
        self.client.get(f"/s/{self.f.pk}/play/?mode=questions")
        self.assertEqual(notifications.unread_count(self.ann, self.f), 0)
        self.assertEqual(notifications.unread_count(self.ann, self.a), 1)

    def test_a_pages_unread_count_is_that_spaces(self, _):
        Notification.objects.create(user=self.ann, couple=self.a, kind=notifications.CHAT)
        self.assertEqual(self.client.get(f"/s/{self.a.pk}/").context["notification_unread"], 1)
        self.assertEqual(self.client.get(f"/s/{self.f.pk}/").context["notification_unread"], 0)

    def test_another_spaces_page_shows_nothing_of_it(self, _):
        for page in PAGES:
            with self.subTest(page=page):
                html = self.client.get(f"/s/{self.b.pk}/{page}").content.decode()
                self.assertNotIn("B's own question?", html)
                self.assertNotIn("Dee", html)

    def test_no_space_action_reaches_another_space(self, _):
        expected = answer(self.client.get(f"/s/{self.missing}/"))
        for body in SPACE_ACTIONS:
            with self.subTest(action=body["action"]):
                self.assertEqual(answer(self.client.post(f"/s/{self.b.pk}/", body)), expected)
        self.b.refresh_from_db()
        self.assertIsNone(self.b.closed_at)
        self.assertEqual(set(Membership.objects.filter(couple=self.b).values_list("comfort", "save_answers",
                                                                                   "left_at")),
                         {(SPICY, False, None)})
        self.assertFalse(Invitation.objects.filter(couple=self.b, used_at__isnull=True).exists())
        self.b_question.refresh_from_db()
        self.assertIsNone(self.b_question.level)

    def test_saved_answers_of_another_space_cant_be_deleted(self, _):
        for body in [{"action": "delete", "record": self.b_record.pk}, {"action": "delete_all", "confirm": "yes"}]:
            response = self.client.post(f"/s/{self.b.pk}/answers/", body)
            self.assertEqual(response.status_code, 404)
        # Not through her own space either.
        self.client.post(f"/s/{self.a.pk}/answers/", {"action": "delete", "record": self.b_record.pk})
        self.client.post(f"/s/{self.f.pk}/answers/", {"action": "delete_all", "confirm": "yes"})
        self.assertTrue(AnswerRecord.objects.filter(pk=self.b_record.pk).exists())

    def test_actions_on_her_own_space_change_only_that_space(self, _):
        self.client.post(f"/s/{self.f.pk}/", {"action": "save_answers_on"})
        self.assertEqual(set(Membership.objects.filter(user=self.ann, save_answers=True)
                             .values_list("couple_id", flat=True)), {self.f.pk})
        self.client.post(f"/s/{self.a.pk}/", {"action": "set_comfort", "level": SWEET})
        self.assertEqual(Membership.objects.get(user=self.ann, couple=self.a).comfort, SWEET)
        self.assertEqual(Membership.objects.get(user=self.cy, couple=self.b).comfort, SPICY)

    def test_forms_come_back_to_the_page_they_were_sent_from(self, _):
        here = f"/s/{self.a.pk}/"
        self.assertRedirects(self.client.post(here, {"action": "save_answers_on"}), here,
                             fetch_redirect_response=False)
        self.assertRedirects(self.client.post(here, {"action": "save_answers_on", "next": f"{here}settings/"}),
                             f"{here}settings/", fetch_redirect_response=False)
        # Never somewhere else, not even another of her spaces.
        for elsewhere in [f"/s/{self.f.pk}/settings/", "https://example.com/", "/settings/"]:
            response = self.client.post(here, {"action": "save_answers_on", "next": elsewhere})
            self.assertRedirects(response, here, fetch_redirect_response=False)

    def test_signed_out_visitors_sign_in_first_whatever_the_id(self, _):
        for space_id in [self.a.pk, *self.outsiders().values()]:
            response = Client().get(f"/s/{space_id}/play/?mode=questions")
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response["Location"].startswith("/accounts/login/"))

    def test_pages_link_within_their_own_space(self, _):
        html = self.client.get(f"/s/{self.f.pk}/").content.decode()
        self.assertIn(f'href="/s/{self.f.pk}/"', html)
        settings_page = self.client.get(f"/s/{self.f.pk}/settings/").content.decode()
        self.assertIn(f'action="/s/{self.f.pk}/"', settings_page)
        self.assertNotIn('action="/space/"', settings_page)
        self.client.get(f"/s/{self.f.pk}/play/?mode=questions")
        play = self.client.get(f"/s/{self.f.pk}/play/?mode=questions").content.decode()
        self.assertIn(f"/ws/s/{self.f.pk}/room/", play)
        self.assertIn(f"/ws/s/{self.f.pk}/chat/", play)
        self.assertIn(f"/api/s/{self.f.pk}/custom-questions/", play)
        self.assertIn(f'data-space-api="/api/s/{self.f.pk}/"', play)
        self.assertNotIn(str(self.a.pk), play)


@mock.patch("play.modes.notify")
class ApiTests(Spaces, TestCase):
    def setUp(self):
        self.make_spaces()
        self.client = signed_in(self.ann)

    def call(self, method, space_id, path, body):
        url = f"/api/s/{space_id}/{path}"
        if method == "get":
            return self.client.get(url)
        return self.client.post(url, body, content_type="application/json")

    def test_members_use_each_api_of_their_space(self, _):
        for method, path, body in APIS:
            with self.subTest(method=method, path=path):
                self.assertIn(self.call(method, self.f.pk, path, body).status_code, (200, 201))

    def test_every_api_answers_outsiders_as_a_missing_space(self, _):
        for method, path, body in APIS:
            expected = answer(self.call(method, self.missing, path, body))
            self.assertEqual(expected[0], 404)
            for name, space_id in self.outsiders().items():
                with self.subTest(method=method, path=path, space=name):
                    self.assertEqual(answer(self.call(method, space_id, path, body)), expected)
        self.assertFalse(CoupleMode.objects.filter(couple=self.b).exists())
        self.assertEqual(list(CustomQuestion.objects.filter(space=self.b)), [self.b_question])

    def test_the_mode_of_one_space_is_not_another_spaces(self, _):
        self.call("post", self.a.pk, "mode/", {"action": "start", "mode": "truth"})
        self.assertEqual(self.call("get", self.a.pk, "mode/", None).json()["mode"], "truth")
        self.assertIsNone(self.call("get", self.f.pk, "mode/", None).json()["mode"])

    def test_notifications_are_listed_per_space(self, _):
        Notification.objects.create(user=self.ann, couple=self.a, kind=notifications.CHAT)
        in_a = self.call("get", self.a.pk, "notifications/", None).json()
        in_f = self.call("get", self.f.pk, "notifications/", None).json()
        self.assertEqual((in_a["unread"], len(in_a["items"])), (1, 1))
        self.assertEqual((in_f["unread"], in_f["items"]), (0, []))
        self.assertEqual(in_a["items"][0]["url"], f"/s/{self.a.pk}/?chat=1")

    def test_the_old_addresses_are_gone(self, _):
        self.assertEqual(self.client.get("/api/space/mode/").status_code, 404)
        self.assertEqual(self.client.post("/api/space/custom-questions/", {"text": "Hi?", "mode": "questions"},
                                          content_type="application/json").status_code, 404)
        self.assertEqual(self.client.get("/api/notifications/").status_code, 404)


class NotificationLinkTests(Spaces, TestCase):
    def setUp(self):
        self.make_spaces()

    def test_someone_elses_notification_answers_like_one_that_doesnt_exist(self):
        ann = signed_in(self.ann)
        expected = answer(ann.post("/notifications/999999/open/"))
        self.assertEqual(expected[0], 404)
        self.assertEqual(answer(ann.post(f"/notifications/{self.b_note.pk}/open/")), expected)
        self.b_note.refresh_from_db()
        self.assertIsNone(self.b_note.read_at)

    def test_a_notification_opens_its_own_space(self):
        note = Notification.objects.create(user=self.cy, couple=self.f, kind=notifications.MODE_REQUESTED)
        response = signed_in(self.cy).post(f"/notifications/{note.pk}/open/")
        self.assertRedirects(response, f"/s/{self.f.pk}/", fetch_redirect_response=False)

    def test_one_left_behind_in_a_closed_space_no_longer_opens(self):
        couples.close_couple(self.cy, self.b)
        self.assertEqual(signed_in(self.cy).post(f"/notifications/{self.b_note.pk}/open/").status_code, 404)

    def test_marking_all_read_is_for_one_space(self):
        Notification.objects.create(user=self.cy, couple=self.f, kind=notifications.CHAT)
        cy = signed_in(self.cy)
        self.assertEqual(cy.post(f"/s/{self.a.pk}/notifications/read-all/").status_code, 404)
        response = cy.post(f"/s/{self.f.pk}/notifications/read-all/")
        self.assertRedirects(response, f"/s/{self.f.pk}/#notifications", fetch_redirect_response=False)
        self.assertEqual(notifications.unread_count(self.cy, self.f), 0)
        self.assertEqual(notifications.unread_count(self.cy, self.b), 1)

    def test_push_links_open_the_space_the_notification_is_about(self):
        with mock.patch("notifications.push.notify_user") as push, self.captureOnCommitCallbacks(execute=True):
            notifications.notify(self.cy.pk, self.f.pk, notifications.ANSWERED, "questions")
        push.assert_called_once_with(self.cy.pk, self.f.pk, notifications.ANSWERED,
                                     f"/s/{self.f.pk}/play/?mode=questions")


@with_chat_key
class ServiceLevelTests(Spaces, TestCase):
    def setUp(self):
        self.make_spaces()

    def test_a_message_in_the_friends_space_tells_only_that_friend(self):
        with self.captureOnCommitCallbacks(execute=True):
            chat.send(self.ann, self.f.pk, "Hi Cy", None)
        self.assertEqual(list(Notification.objects.filter(kind=notifications.CHAT).exclude(pk=self.b_note.pk)
                              .values_list("user__email", "couple_id")), [("cy@example.com", self.f.pk)])

    def test_the_export_holds_her_spaces_and_nothing_of_anyone_elses(self):
        chat.send(self.dee, self.b.pk, "Only for Cy", None)
        chat.send(self.ann, self.f.pk, "Friends hello", None)
        exported = json.dumps(export_for(self.ann), default=str)
        self.assertIn("Friends hello", exported)
        self.assertNotIn("Only for Cy", exported)
        self.assertNotIn("B's own question?", exported)
        self.assertEqual(len(export_for(self.ann)["spaces"]), 2)


class OldAddressTests(Spaces, TestCase):
    def setUp(self):
        self.make_spaces()
        self.client = signed_in(self.ann)

    def test_old_pages_lead_to_the_same_page_of_the_space_she_opened_last(self):
        Membership.objects.filter(user=self.ann, couple=self.f).update(last_opened_at=timezone.now())
        Membership.objects.filter(user=self.ann, couple=self.a).update(
            last_opened_at=timezone.now() - timedelta(days=1))
        for old, new in [("/space/", ""), ("/modes/", "modes/"), ("/play/?mode=truth", "play/?mode=truth"),
                         ("/answers/", "answers/"), ("/settings/", "settings/")]:
            with self.subTest(old):
                self.assertRedirects(self.client.get(old), f"/s/{self.f.pk}/{new}",
                                     fetch_redirect_response=False)

    def test_the_games_page_of_before_is_the_space_page_now(self):
        self.assertRedirects(self.client.get(f"/s/{self.f.pk}/modes/"), f"/s/{self.f.pk}/")

    def test_without_a_space_the_old_pages_lead_to_the_hub(self):
        loner = signed_in(make_user("lo@example.com"))
        for old in ["/space/", "/modes/", "/play/?mode=truth", "/answers/"]:
            with self.subTest(old):
                self.assertRedirects(loner.get(old), "/spaces/", fetch_redirect_response=False)
        self.assertNotIn("/s/", loner.get("/spaces/").content.decode().replace("/static/", ""))
        self.assertEqual(loner.get("/settings/").status_code, 200)  # Account settings only.


class NoOldHelpersTests(TestCase):
    """The helpers that picked "the" space for someone are gone: every
    caller names the space it acts on."""

    OLD = re.compile(r"\b(only_space|active_couple|active_membership|partner_of|couple_member_required)\b")

    def test_no_application_code_uses_them(self):
        root = Path(__file__).resolve().parent.parent
        offenders = []
        for path in root.rglob("*.py"):
            relative = path.relative_to(root).as_posix()
            if relative.startswith((".venv/", "staticfiles/")) or "/migrations/" in relative \
                    or "/tests/" in relative or path.name.startswith("test") or path.name == "for_tests.py":
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if self.OLD.search(line):
                    offenders.append(f"{relative}:{number}")
        self.assertEqual(offenders, [])


@with_chat_key
@override_settings(ALLOWED_HOSTS=["me-nd-you.onrender.com"])
class SocketTests(Spaces, TransactionTestCase):
    serialized_rollback = True
    ORIGIN = b"https://me-nd-you.onrender.com"

    def setUp(self):
        self.make_spaces()
        self.cookies = {}
        for user in (self.ann, self.ben, self.cy, self.dee):
            client = signed_in(user)
            self.cookies[user.pk] = f"sessionid={client.cookies['sessionid'].value}".encode()

    def run_async(self, scenario):
        async def wrapper():
            return await scenario(importlib.reload(me_nd_you.asgi).application)
        return async_to_sync(wrapper)()

    def page(self, app, user, path):
        return WebsocketCommunicator(app, path, headers=[(b"origin", self.ORIGIN), (b"cookie", self.cookies[user.pk])])

    @staticmethod
    async def attempt(page):
        try:
            return await page.connect()
        except ValueError:  # No such route.
            return ("no route", None)

    @staticmethod
    async def messages(page, timeout=1):
        got = []
        while not await page.receive_nothing(timeout=timeout):
            data = await page.receive_json_from(timeout=timeout)
            if data["type"] == "message":
                got.append(data["message"]["text"])
        return got

    def sockets(self, space_id):
        return [f"/ws/s/{space_id}/chat/", f"/ws/s/{space_id}/room/questions/questions/"]

    def test_members_connect_to_their_spaces_sockets(self):
        async def scenario(app):
            results = []
            for space in (self.a, self.f):
                for path in self.sockets(space.pk):
                    page = self.page(app, self.ann, path)
                    results.append((await self.attempt(page))[0])
                    await page.disconnect()
            return results

        self.assertEqual(self.run_async(scenario), [True] * 4)

    def test_outsiders_are_refused_exactly_as_for_a_missing_space(self):
        async def scenario(app):
            results = {}
            for name, space_id in {"missing": self.missing, **self.outsiders()}.items():
                for kind, path in zip(("chat", "room"), self.sockets(space_id)):
                    results[name, kind] = await self.attempt(self.page(app, self.ann, path))
            return results

        results = self.run_async(scenario)
        for kind in ("chat", "room"):
            self.assertEqual(results["missing", kind][0], False)
            for name in ("other", "closed"):
                with self.subTest(kind=kind, space=name):
                    self.assertEqual(results[name, kind], results["missing", kind])
        self.assertFalse(GameRoom.objects.filter(couple=self.b).exists())

    def test_the_old_socket_addresses_are_gone(self):
        async def scenario(app):
            return [(await self.attempt(self.page(app, self.ann, path)))[0]
                    for path in ("/ws/chat/", "/ws/room/questions/questions/")]

        self.assertEqual(self.run_async(scenario), ["no route", "no route"])

    def test_messages_stay_in_their_space(self):
        """Ann writes in F; Cy sees it in F only. Ben (A) and Dee (B) never
        see it, nor do Ann's and Cy's own A and B chats."""

        async def scenario(app):
            pages = {}
            for who, space in [("ann_f", self.f), ("ann_a", self.a), ("ben_a", self.a),
                               ("cy_f", self.f), ("cy_b", self.b), ("dee_b", self.b)]:
                user = {"ann": self.ann, "ben": self.ben, "cy": self.cy, "dee": self.dee}[who.split("_")[0]]
                pages[who] = self.page(app, user, f"/ws/s/{space.pk}/chat/")
                assert (await pages[who].connect())[0], who
            for page in pages.values():
                await self.messages(page)  # The history, presence and the like.
            await pages["ann_f"].send_json_to({"type": "send", "text": "Only for F", "requestId": str(uuid.uuid4())})
            got = {who: await self.messages(page) for who, page in pages.items()}
            for page in pages.values():
                await page.disconnect()
            return got

        got = self.run_async(scenario)
        self.assertEqual(got, {"ann_f": ["Only for F"], "cy_f": ["Only for F"],
                               "ann_a": [], "ben_a": [], "cy_b": [], "dee_b": []})

    # Spaces checkpoint 5: presence, the mode banner's notices and "read"
    # events are per space. Ann is in A (with Ben) and F (with Cy): what she
    # does in one never shows in the other.

    @staticmethod
    async def frames(page, timeout=0.7):
        got = []
        while not await page.receive_nothing(timeout=timeout):
            got.append(json.loads((await page.receive_output(timeout=1))["text"]))
        return got

    def test_presence_is_per_space(self):
        async def scenario(app):
            ben = self.page(app, self.ben, f"/ws/s/{self.a.pk}/chat/")
            cy = self.page(app, self.cy, f"/ws/s/{self.f.pk}/chat/")
            assert (await ben.connect())[0] and (await cy.connect())[0]
            await self.frames(ben), await self.frames(cy)
            ann = self.page(app, self.ann, f"/ws/s/{self.a.pk}/chat/")  # Ann opens A only.
            assert (await ann.connect())[0]
            await ann.send_json_to({"type": "presence", "where": "play:spicy"})
            await ann.send_json_to({"type": "typing"})
            seen = {"ben": await self.frames(ben), "cy": await self.frames(cy)}
            again = self.page(app, self.cy, f"/ws/s/{self.f.pk}/chat/")  # Cy opens F afresh.
            assert (await again.connect())[0]
            seen["cy_fresh"] = await self.frames(again)
            for page in (ben, cy, ann, again):
                await page.disconnect()
            return seen

        seen = self.run_async(scenario)
        about_ann = [f["partner"] for f in seen["ben"] if f["type"] == "presence"]
        self.assertEqual(about_ann[-1]["where"], "play:spicy")
        self.assertIn({"type": "typing"}, seen["ben"])
        self.assertEqual([f for f in seen["cy"] if f["type"] in ("presence", "typing")], [])
        fresh = [f["partner"] for f in seen["cy_fresh"] if f["type"] == "presence"]
        self.assertTrue(fresh and all(not p["online"] and p["where"] is None for p in fresh), fresh)

    def test_mode_notices_reach_only_that_spaces_pages(self):
        async def scenario(app):
            in_a = self.page(app, self.ann, f"/ws/s/{self.a.pk}/chat/")
            in_f = self.page(app, self.ann, f"/ws/s/{self.f.pk}/chat/")
            assert (await in_a.connect())[0] and (await in_f.connect())[0]
            await self.frames(in_a), await self.frames(in_f)
            await in_a_thread(modes.start, self.ben, self.a, "truth")
            got = {"a": await self.frames(in_a), "f": await self.frames(in_f)}
            await in_a.disconnect(), await in_f.disconnect()
            return got

        got = self.run_async(scenario)
        self.assertIn("truth", [f.get("mode") for f in got["a"] if f["type"] == "mode"])
        self.assertEqual([f for f in got["f"] if f["type"] == "mode"], [])

    def test_reading_in_one_space_tells_only_that_spaces_devices(self):
        message = chat.send(self.cy, self.f.pk, "Read me", None)

        async def scenario(app):
            phone = self.page(app, self.ann, f"/ws/s/{self.f.pk}/chat/")
            laptop = self.page(app, self.ann, f"/ws/s/{self.f.pk}/chat/")
            couple = self.page(app, self.ann, f"/ws/s/{self.a.pk}/chat/")
            for page in (phone, laptop, couple):
                assert (await page.connect())[0]
                await self.frames(page)
            await phone.send_json_to({"type": "read", "upTo": message.pk})
            got = {"laptop": await self.frames(laptop), "couple": await self.frames(couple)}
            for page in (phone, laptop, couple):
                await page.disconnect()
            return got

        got = self.run_async(scenario)
        self.assertIn({"type": "read", "upTo": message.pk}, got["laptop"])
        self.assertEqual([f for f in got["couple"] if f["type"] in ("read", "seen")], [])

    # Leaving, closure and account deletion: every open socket of the
    # spaces that close is told and closed at once; nothing more gets
    # through, and it can't reconnect. Other spaces stay open.

    @staticmethod
    async def ends(page):
        """True if the socket closes within 2 seconds (after any final
        "forbidden" error), False if it stays open. (receive_nothing first:
        a timed-out receive would cancel a connection that stays open.)"""
        while not await page.receive_nothing(timeout=2):
            if (await page.receive_output(timeout=1))["type"] == "websocket.close":
                return True
        return False

    def cut_off(self, act, expect_closed):
        """Open chat and room sockets for Ann and Ben in A, Ann and Cy in F;
        run `act` (in a thread); return which closed, whether each closed
        space refuses new connections and messages, and whether a message
        in a space still open gets through."""
        sockets = [("ann", self.a), ("ben", self.a), ("ann", self.f), ("cy", self.f)]
        users = {"ann": self.ann, "ben": self.ben, "cy": self.cy}

        async def scenario(app):
            pages = {}
            for who, space in sockets:
                for kind, path in zip(("chat", "room"), self.sockets(space.pk)):
                    page = self.page(app, users[who], path)
                    assert (await page.connect())[0], (who, kind)
                    pages[who, space.kind, kind] = page
            for page in pages.values():
                while not await page.receive_nothing(timeout=0.5):  # Settle first.
                    await page.receive_output(timeout=1)
            await in_a_thread(act)
            result = {key: await self.ends(page) for key, page in pages.items()}
            refused = {}
            for space in {self.a, self.f}:
                if space.kind in expect_closed:
                    for kind, path in zip(("chat", "room"), self.sockets(space.pk)):
                        again = self.page(app, self.ben if space == self.a else self.cy, path)
                        refused[space.kind, kind] = not (await self.attempt(again))[0]
            still = None
            if "friends" not in expect_closed:
                await pages["ann", "friends", "chat"].send_json_to(
                    {"type": "send", "text": "Still open", "requestId": str(uuid.uuid4())})
                still = await self.messages(pages["cy", "friends", "chat"])
            for page in pages.values():
                await page.disconnect()
            return result, refused, still

        result, refused, still = self.run_async(scenario)
        for (who, kind_of_space, kind), closed in result.items():
            with self.subTest(who=who, space=kind_of_space, socket=kind):
                self.assertEqual(closed, kind_of_space in expect_closed)
        self.assertTrue(all(refused.values()), refused)
        for space in (self.a, self.f):
            if space.kind in expect_closed:
                with self.assertRaises(chat.Forbidden):  # No more messages, from anyone.
                    chat.send(self.ben if space == self.a else self.cy, space.pk, "Anyone there?", None)
        if still is not None:
            self.assertEqual(still, ["Still open"])

    def test_leaving_cuts_off_that_space_only(self):
        def leave():
            response = signed_in(self.ann).post(f"/s/{self.a.pk}/", {"action": "leave_couple", "confirm": "yes"},
                                                HTTP_HOST="me-nd-you.onrender.com", secure=True)
            assert response.status_code == 302, response.status_code

        self.cut_off(leave, expect_closed={"couple"})

    def test_a_closure_by_the_partner_cuts_off_both_of_them(self):
        self.cut_off(lambda: couples.close_couple(self.ben, self.a), expect_closed={"couple"})

    def test_deleting_the_account_cuts_off_every_space_of_it(self):
        from accounts import deletion

        self.cut_off(lambda: deletion.request_deletion(self.ann), expect_closed={"couple", "friends"})

    def test_closing_one_space_leaves_the_other_open(self):
        async def scenario(app):
            in_a = self.page(app, self.ann, f"/ws/s/{self.a.pk}/chat/")
            in_f = self.page(app, self.ann, f"/ws/s/{self.f.pk}/chat/")
            assert (await in_a.connect())[0] and (await in_f.connect())[0]
            await self.messages(in_a), await self.messages(in_f)
            import asyncio
            await in_a_thread(couples.close_couple, self.ben, self.a)
            closed = await in_a.receive_output(timeout=2), await in_a.receive_output(timeout=2)
            await in_f.send_json_to({"type": "send", "text": "Still here", "requestId": str(uuid.uuid4())})
            still = await self.messages(in_f)
            await in_f.disconnect()
            return closed, still

        closed, still = self.run_async(scenario)
        self.assertEqual(closed[1]["type"], "websocket.close")
        self.assertEqual(still, ["Still here"])
