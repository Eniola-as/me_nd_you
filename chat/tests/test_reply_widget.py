"""Replying in the chat widget (owner, 2026-11-27): "Reply" in a
message's menu and beside it on computers, a "Replying to {Name}" bar with
a short preview and an ✕ above the typing box, and a small quote on each
reply that jumps to the original when tapped."""

from django.test import Client, TestCase

from . import make_couple


class ReplyWidgetTests(TestCase):
    def setUp(self):
        space, (ann, _ben) = make_couple("ann@example.com", "ben@example.com")
        client = Client()
        client.force_login(ann)
        self.html = client.get(f"/s/{space.pk}/").content.decode()

    def test_the_reply_helpers_are_loaded(self):
        self.assertIn("js/chat-reply.js", self.html)
        self.assertLess(self.html.index("js/chat-reply.js"), self.html.index("window.meYouReply"))

    def test_the_replying_bar_sits_above_the_typing_box(self):
        bar = self.html.index('id="chat-reply"')
        self.assertLess(bar, self.html.index('id="chat-form"'))
        self.assertIn('id="chat-reply-label"', self.html)
        self.assertIn('id="chat-reply-preview"', self.html)
        self.assertIn('id="chat-reply-cancel" aria-label="Cancel the reply"', self.html)

    def test_reply_is_in_a_messages_menu_and_beside_it_on_computers(self):
        self.assertIn('action("Reply", "reply"', self.html)
        self.assertIn('tool("Reply", "reply", () => startReply(item.id))', self.html)
        self.assertRegex(self.html, r"@media \(hover: hover\) and \(pointer: fine\) \{\s*#chat-messages li:hover \.message-tools")

    def test_a_quote_jumps_to_the_original_and_escape_cancels_a_reply(self):
        self.assertIn("window.meYouReply.quoteText(item.replyTo", self.html)
        self.assertIn("chat.jumpTo(item.replyTo.id)", self.html)
        # Escape cancels a reply before it closes the chat.
        self.assertIn("else if (chat.state.replyingTo) chat.cancelReply();", self.html)
        self.assertIn("window.meYouReply.GONE", self.html)
