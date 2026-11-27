"""Replying to a chat message (owner, 2026-11-27). A reply stores only a
link to the earlier message (its id), never a copy of its text, so
encryption and deletion work as before. The earlier message must be in the
same couple space, and a reply to one that was deleted in the meantime is
refused: "That message was deleted." """

import uuid

from django.test import TestCase

from chat import crypto, services
from chat.models import ChatMessage

from . import make_couple, with_chat_key


@with_chat_key
class ReplyTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.original = services.send(self.ann, self.couple.pk, "The original message", None)

    def reply(self, user, reply_to, text="A reply", request_id=None):
        return services.send(user, self.couple.pk, text, request_id, reply_to=reply_to)

    def test_a_reply_stores_only_the_earlier_messages_id(self):
        reply = self.reply(self.ben, self.original.pk)
        stored = ChatMessage.objects.get(pk=reply.pk)
        self.assertEqual(stored.replies_to, self.original.pk)
        self.assertEqual(crypto.decrypt(stored.body), "A reply")
        row = ChatMessage.objects.filter(pk=reply.pk).values().get()
        self.assertNotIn("The original message", str(row))

    def test_you_can_reply_to_your_own_message(self):
        self.assertEqual(self.reply(self.ann, self.original.pk).replies_to, self.original.pk)

    def test_a_message_without_a_reply_has_no_link(self):
        self.assertIsNone(services.send(self.ben, self.couple.pk, "Plain", None).replies_to)

    def test_another_couples_message_is_refused_without_saying_it_exists(self):
        other, (cy, _dee) = make_couple("cy@example.com", "dee@example.com")
        theirs = services.send(cy, other.pk, "Not yours", None)
        # The same answer as for a deleted one, so ids elsewhere stay unknown.
        with self.assertRaisesMessage(services.Invalid, "That message was deleted."):
            self.reply(self.ben, theirs.pk)
        self.assertFalse(ChatMessage.objects.filter(author=self.ben).exists())

    def test_a_reply_to_a_deleted_message_is_refused(self):
        services.delete(self.ann, self.couple.pk, self.original.pk)
        with self.assertRaisesMessage(services.Invalid, "That message was deleted."):
            self.reply(self.ben, self.original.pk)
        self.assertFalse(ChatMessage.objects.filter(author=self.ben).exists())

    def test_a_bad_link_is_refused(self):
        for bad in ("1", 0, -3, True, 1.5, [1]):
            with self.assertRaisesMessage(services.Invalid, "That message isn't in this chat."):
                self.reply(self.ben, bad)

    def test_deleting_the_original_later_keeps_the_link(self):
        reply = self.reply(self.ben, self.original.pk)
        services.delete(self.ann, self.couple.pk, self.original.pk)
        self.assertEqual(ChatMessage.objects.get(pk=reply.pk).replies_to, self.original.pk)

    def test_a_retried_send_is_saved_once(self):
        request = str(uuid.uuid4())
        first = self.reply(self.ben, self.original.pk, request_id=request)
        again = self.reply(self.ben, self.original.pk, request_id=request)
        self.assertEqual(first.pk, again.pk)
        self.assertEqual(ChatMessage.objects.filter(author=self.ben).count(), 1)
