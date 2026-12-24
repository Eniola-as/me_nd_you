"""The first five minutes (jury round 1, 2026-12-24): a new space has its
link ready to send, someone who opens it sees who invited them before
signing up, the tour never covers an invitation, and whoever sent the link
hears that it worked."""

import re
from urllib.parse import unquote

from django.core.cache import cache
from django.test import Client, TestCase

from couples.tests import make_user
from couples import services
from couples.for_tests import the_space
from notifications.models import Notification


def signed_in(user):
    client = Client()
    client.force_login(user)
    return client


class SendingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.ann = make_user("ann@example.com")
        self.client = signed_in(self.ann)

    def start(self, action="create_couple"):
        self.client.post("/spaces/", {"action": action})
        return self.client.get(f"/s/{the_space(self.ann).pk}/").content.decode()

    def test_a_new_space_has_its_link_ready_with_ways_to_send_it(self):
        page = self.start()
        link = re.search(r"http://testserver/invite/#[A-Za-z0-9_-]+", page).group(0)
        whatsapp = re.search(r'href="https://wa\.me/\?text=([^"]+)"', page).group(1)
        self.assertIn(link, unquote(whatsapp))  # The # is escaped, so the whole link arrives.
        self.assertNotIn("#", whatsapp)
        self.assertIn('id="invite-copy"', page)
        self.assertIn("js/invite-send.js", page)

    def test_a_friends_space_message_is_not_romantic(self):
        page = self.start("create_friends")
        text = unquote(re.search(r'href="https://wa\.me/\?text=([^"]+)"', page).group(1))
        self.assertIn("Think you know me?", text)
        self.assertNotIn("private space", text)


class OpeningTests(TestCase):
    def setUp(self):
        cache.clear()
        self.ann, self.ben = make_user("ann@example.com"), make_user("ben@example.com")
        self.ann.display_name = "Ann"
        self.ann.save()
        self.space = services.create_couple(self.ann)
        self.token = services.create_invitation(self.ann, self.space)

    def open(self, client):
        client.post("/invite/", {"token": self.token})
        return client.get("/invite/welcome/")

    def test_it_says_who_invited_you_with_a_new_account_first(self):
        page = self.open(Client()).content.decode()
        self.assertIn("Ann invited you to play", page)
        self.assertLess(page.index("/accounts/register/"), page.index("/accounts/login/"))
        self.assertNotIn(self.token, page)
        self.assertNotIn("ann@example.com", page)

    def test_a_used_up_link_says_so_and_is_forgotten(self):
        services.revoke_invitations(self.ann, self.space)
        visitor = Client()
        self.assertContains(self.open(visitor), "This link has stopped working")
        self.assertNotIn("pending_invite", visitor.session)

    def test_without_a_link_there_is_nothing_to_welcome(self):
        self.assertRedirects(Client().get("/invite/welcome/"), "/invite/", fetch_redirect_response=False)
        self.assertRedirects(signed_in(self.ben).get("/invite/welcome/"), "/space/", fetch_redirect_response=False)

    def test_the_tour_waits_until_the_invitation_is_answered(self):
        ben = signed_in(self.ben)
        ben.post("/invite/", {"token": self.token})
        self.assertContains(ben.get("/spaces/"), "const waiting = true")
        ben.post("/spaces/", {"action": "accept_invite"})  # Both are here now.
        self.assertContains(ben.get("/space/", follow=True), "const waiting = false")

    def test_joining_tells_whoever_sent_the_link(self):
        ben = signed_in(self.ben)
        ben.post("/invite/", {"token": self.token})
        self.assertFalse(Notification.objects.exists())
        ben.post("/spaces/", {"action": "accept_invite"})
        note = Notification.objects.get()
        self.assertEqual((note.user, note.kind), (self.ann, "partner_joined"))
        self.assertFalse(Notification.objects.filter(user=self.ben).exists())

    def test_the_link_preview_never_names_anyone(self):
        page = Client().get("/invite/").content.decode()
        self.assertIn("og:title", page)
        self.assertNotIn("Ann", page)
