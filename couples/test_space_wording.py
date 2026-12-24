"""Spaces checkpoint 8: the words. In a friends space the other member is
"your friend" and the space a "friends space", everywhere a person can see
it; a couple space keeps its wording exactly. Pages for no space or for
several speak of spaces."""

import re
from unittest import mock

from django.core import mail
from django.test import RequestFactory, TestCase, override_settings
from django.utils.html import strip_tags

from couples import services
from couples.models import FRIENDS
from couples.notices import send_closure_notices
from couples.test_space_isolation import make_user, signed_in
from notifications import services as notifications
from play import modes
from play.models import DailyDay

FRIENDS_PAGES = ["", "modes/", "play/?mode=questions", "play/?mode=would", "answers/", "settings/"]


def visible(html):
    """The text a person reads: no scripts, styles or comments, and not the
    tour (it explains the whole app, couple spaces too)."""
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S)
    html = re.sub(r'<dialog id="tour".*?</dialog>', " ", html, flags=re.S)
    return " ".join(strip_tags(html).split()).replace("&#x27;", "'")


@mock.patch("play.modes.notify")
class FriendsWordingTests(TestCase):
    def setUp(self):
        self.ann = make_user("ann@example.com")
        self.cy = make_user("cy@example.com")
        self.ann.display_name = self.cy.display_name = ""
        self.ann.save()
        self.cy.save()
        self.f = services.create_space(self.ann, FRIENDS)
        self.client = signed_in(self.ann)

    def test_no_page_of_a_friends_space_says_partner_or_couple(self, _):
        pages = {}
        for page in FRIENDS_PAGES[:2]:  # Before the friend joins too.
            pages[f"alone {page}"] = visible(self.client.get(f"/s/{self.f.pk}/{page}").content.decode())
        services.redeem_invitation(self.cy, services.create_invitation(self.ann, self.f))
        for page in FRIENDS_PAGES:
            if page.startswith("play/?mode=would"):
                modes.request_switch(self.ann, self.f, "would", modes.snapshot(self.f, self.ann)["version"])
                modes.respond(self.cy, self.f, True, modes.snapshot(self.f, self.cy)["version"])
            pages[page] = visible(self.client.get(f"/s/{self.f.pk}/{page}").content.decode())
        # The day's question is picked at random, and a hot take about dating
        # may say "partner"; this is about the app's own words.
        asked = [visible(text) for text in
                 DailyDay.objects.filter(couple=self.f).values_list("question__text", flat=True)]
        self.assertTrue(asked)
        for page, text in pages.items():
            with self.subTest(page=page):
                for question in asked:
                    text = text.replace(question, "")
                self.assertNotRegex(text, r"(?i)\bpartners?\b")
                self.assertNotRegex(text, r"(?i)couple space")
        self.assertIn("Your friends space", pages[""])
        self.assertIn("You Your friend", pages[""])  # Both names, either side of the tree.
        self.assertIn("Invite your friend", pages["alone "])

    def test_names_sent_to_the_page_say_friend(self, _):
        from chat import services as chat

        self.assertEqual(chat.history(self.ann, self.f.pk)["partner"], "Your friend")  # Before anyone joins.
        services.redeem_invitation(self.cy, services.create_invitation(self.ann, self.f))
        self.assertEqual(chat.history(self.ann, self.f.pk)["partner"], "Your friend")
        self.assertEqual(modes.page_context(self.ann, self.f)["mode_partner"], "Your friend")
        notifications.notify(self.ann.pk, self.f.pk, notifications.CHAT)
        self.assertEqual(notifications.recent(self.ann, self.f)[0]["text"], "Your friend sent you a message")

    def test_the_hub_lists_it_as_a_friends_space(self, _):
        html = visible(self.client.get("/spaces/").content.decode())
        self.assertIn("Friends space (invite your friend)", html)

    def test_leaving_says_friends_space(self, _):
        services.redeem_invitation(self.cy, services.create_invitation(self.ann, self.f))
        response = self.client.post(f"/s/{self.f.pk}/", {"action": "leave_couple", "confirm": "yes"}, follow=True)
        self.assertIn("You left. The friends space is closed for both of you.", response.content.decode())
        notice = visible(signed_in(self.cy).get("/spaces/").content.decode())
        self.assertIn("Your friends space has closed. If this was a mistake, you and your friend can contact us", notice)


@override_settings(EMAIL_ENABLED=True, PRIVACY_CONTACT_EMAIL="privacy@example.com")
class EmailWordingTests(TestCase):
    def closed_email(self, kind):
        ann, cy = make_user(f"ann-{kind}@example.com"), make_user(f"cy-{kind}@example.com")
        space = services.create_space(ann, kind)
        services.redeem_invitation(cy, services.create_invitation(ann, space))
        space = services.close_couple(ann, space)
        mail.outbox.clear()
        send_closure_notices(RequestFactory().get("/"), space)
        return [m for m in mail.outbox if m.to == [cy.email]][0]

    def test_a_friends_space_closing(self):
        message = self.closed_email(FRIENDS)
        self.assertEqual(message.subject, "Your Me & You friends space has closed")
        self.assertIn("Your friends space on Me & You has closed.", message.body)
        self.assertIn("you and your friend can contact us", message.body)
        self.assertNotIn("partner", message.body + message.alternatives[0][0])

    def test_a_couple_space_closing_keeps_its_approved_wording(self):
        message = self.closed_email("couple")
        self.assertEqual(message.subject, "Your Me & You couple space has closed")
        self.assertIn("Your couple space on Me & You has closed. It's no longer visible in the app.", message.body)
        self.assertIn("you and your partner can contact us before", message.body)

    def test_deleting_an_account_in_several_spaces(self):
        ann, ben, cy = (make_user(f"{n}@example.com") for n in ("ann", "ben", "cy"))
        a = services.create_couple(ann)
        services.redeem_invitation(ben, services.create_invitation(ann, a))
        f = services.create_space(ann, FRIENDS)
        services.redeem_invitation(cy, services.create_invitation(ann, f))
        ann.set_password("a-long-passphrase-1")
        ann.save()
        client = signed_in(ann)
        client.post("/accounts/profile/delete/", {"password": "a-long-passphrase-1", "confirm": "yes"})
        own = [m for m in mail.outbox if m.to == ["ann@example.com"]][0]
        self.assertIn("Your spaces have closed, for both people in each.", own.body)
        cy_mail = [m for m in mail.outbox if m.to == ["cy@example.com"]][0]
        self.assertEqual(cy_mail.subject, "Your Me & You friends space has closed")
        ben_mail = [m for m in mail.outbox if m.to == ["ben@example.com"]][0]
        self.assertEqual(ben_mail.subject, "Your Me & You couple space has closed")
