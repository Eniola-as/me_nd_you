"""How a reply is shown (owner, 2026-11-27): each viewer gets a small quote
of the earlier message, whose it is and its first line, worked out when
shown, never stored. If the earlier message is gone: "Message no longer
available" (the quote says gone). Over the WebSocket, `send` takes
`replyTo`. Download my data has the reply link (the id) only.
Notifications never include the quoted text."""

import json
from unittest import mock

from django.test import TestCase, TransactionTestCase, override_settings

from accounts.export import export_for
from chat import services
from chat.tests import test_consumers
from chat.tests.test_consumers import cookie_for, send as send_frame
from notifications.models import Notification

from . import make_couple, with_chat_key


@with_chat_key
class QuoteTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.original = services.send(self.ann, self.couple.pk, "First line of it\nSecond line", None)

    def reply(self, user=None, reply_to=None, text="A reply"):
        return services.send(user or self.ben, self.couple.pk, text, None,
                             reply_to=reply_to or self.original.pk)

    def shown(self, message, viewer):
        return services.message_for(viewer, self.couple.pk, message.pk)

    def test_the_quote_has_whose_it_is_and_the_first_line(self):
        reply = self.reply()
        self.assertEqual(self.shown(reply, self.ben)["replyTo"],
                         {"id": self.original.pk, "fromYou": False, "preview": "First line of it"})
        self.assertEqual(self.shown(reply, self.ann)["replyTo"],
                         {"id": self.original.pk, "fromYou": True, "preview": "First line of it"})

    def test_a_long_first_line_is_shortened(self):
        long = services.send(self.ann, self.couple.pk, "x" * 200, None)
        preview = self.shown(self.reply(reply_to=long.pk), self.ben)["replyTo"]["preview"]
        self.assertEqual(preview, "x" * 80 + "…")

    def test_a_message_that_isnt_a_reply_has_no_quote(self):
        self.assertNotIn("replyTo", self.shown(self.original, self.ben))

    def test_a_deleted_original_shows_as_gone(self):
        reply = self.reply()
        services.delete(self.ann, self.couple.pk, self.original.pk)
        self.assertEqual(self.shown(reply, self.ben)["replyTo"], {"id": self.original.pk, "gone": True})

    def test_a_link_to_another_couples_message_never_shows_its_text(self):
        """send() refuses this; if a link ever pointed elsewhere, the quote
        still only looks in this chat."""
        other, (cy, _dee) = make_couple("cy@example.com", "dee@example.com")
        theirs = services.send(cy, other.pk, "Their secret", None)
        reply = self.reply()
        from chat.models import ChatMessage
        ChatMessage.objects.filter(pk=reply.pk).update(replies_to=theirs.pk)
        self.assertEqual(self.shown(reply, self.ben)["replyTo"], {"id": theirs.pk, "gone": True})
        self.assertNotIn("Their secret", json.dumps(services.history(self.ben, self.couple.pk)))

    def test_history_quotes_replies_with_one_extra_query(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as without_replies:
            services.history(self.ben, self.couple.pk)
        for n in range(5):
            self.reply(text=f"Reply {n}")
        with self.assertNumQueries(len(without_replies) + 1):  # One query for all the originals.
            page = services.history(self.ben, self.couple.pk)
        replies = [m for m in page["messages"] if "replyTo" in m]
        self.assertEqual(len(replies), 5)
        self.assertTrue(all(m["replyTo"]["preview"] == "First line of it" for m in replies))

    def test_the_export_has_only_the_link(self):
        reply = self.reply()
        messages = export_for(self.ben)["couple_spaces"][0]["chat_messages"]
        self.assertEqual([m["reply_to"] for m in messages], [self.original.pk])
        self.assertEqual(messages[0]["id"], reply.pk)
        self.assertNotIn("First line of it", json.dumps(messages))  # Ann's text isn't Ben's to download.

    def test_notifications_never_quote(self):
        with mock.patch("notifications.push.notify_user") as push, self.captureOnCommitCallbacks(execute=True):
            self.reply(text="My answer")
        note = Notification.objects.get(user=self.ann)
        self.assertEqual(note.kind, "chat_message")
        self.assertNotIn("First line", str(push.call_args) + str(note.__dict__))


@with_chat_key
@override_settings(ALLOWED_HOSTS=["me-nd-you.onrender.com"])
class ReplyOverSocketTests(TransactionTestCase):
    """Over the chat WebSocket (helpers from test_consumers)."""

    serialized_rollback = True
    run_async = test_consumers.ChatSocketTests.run_async
    page = staticmethod(test_consumers.ChatSocketTests.page)
    open = test_consumers.ChatSocketTests.open
    next_frame = staticmethod(test_consumers.ChatSocketTests.next_frame)
    everything = staticmethod(test_consumers.ChatSocketTests.everything)

    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.cookies = {"ann": cookie_for(self.ann), "ben": cookie_for(self.ben)}

    def test_a_reply_reaches_both_with_its_quote(self):
        original = services.send(self.ann, self.couple.pk, "Over the socket", None)

        async def scenario(app):
            (a, _), (b, _) = await self.open(app, "ann"), await self.open(app, "ben")
            await b.send_json_to({**send_frame("Replying"), "replyTo": original.pk})
            got_a, got_b = await self.everything(a), await self.everything(b)
            await a.disconnect(); await b.disconnect()
            return got_a, got_b

        (to_ann,), (to_ben,) = self.run_async(scenario)
        self.assertEqual(to_ann["message"]["replyTo"], {"id": original.pk, "fromYou": True, "preview": "Over the socket"})
        self.assertEqual(to_ben["message"]["replyTo"]["fromYou"], False)

    def test_a_refused_reply_says_why(self):
        original = services.send(self.ann, self.couple.pk, "Soon gone", None)
        services.delete(self.ann, self.couple.pk, original.pk)

        async def scenario(app):
            b, _ = await self.open(app, "ben")
            await b.send_json_to({**send_frame("Too late", "22222222-2222-4222-8222-222222222222"),
                                  "replyTo": original.pk})
            got = await self.everything(b)
            await b.disconnect()
            return got

        (error,) = self.run_async(scenario)
        self.assertEqual((error["type"], error["reason"], error["detail"]),
                         ("error", "invalid", "That message was deleted."))
