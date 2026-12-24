"""Swipe to reply in the chat widget (owner, 2026-11-27): on phones, a
message swiped right slides with a reply arrow; past the catch point it
vibrates where supported and letting go starts a reply. Up and down stays
a normal scroll (touch-action: pan-y), and a mouse never swipes (computers
have the hover arrow and "Reply"). The steps are static/js/chat-swipe.js."""

from django.test import Client, TestCase

from . import make_couple


class SwipeWidgetTests(TestCase):
    def setUp(self):
        space, (ann, _ben) = make_couple("ann@example.com", "ben@example.com")
        client = Client()
        client.force_login(ann)
        self.html = client.get(f"/s/{space.pk}/").content.decode()

    def test_the_swipe_steps_are_loaded_before_use(self):
        self.assertIn("js/chat-swipe.js", self.html)
        self.assertLess(self.html.index("js/chat-swipe.js"), self.html.index("window.meYouSwipe.createSwipe()"))

    def test_scrolling_up_and_down_stays_native(self):
        import re
        rule = re.search(r"#chat-messages li \{([^}]*)\}", self.html).group(1)
        self.assertIn("touch-action: pan-y;", rule)
        self.assertIn('list.addEventListener("pointercancel", endSwipe)', self.html)

    def test_only_touch_swipes(self):
        self.assertIn('if (e.pointerType === "mouse") return;', self.html)

    def test_the_catch_vibrates_and_letting_go_replies(self):
        self.assertIn("if (step.justCaught && window.meYouFeedback) window.meYouFeedback.pulse();", self.html)
        self.assertIn("const reply = swipe.end();", self.html)
        self.assertIn("startReply(Number(caught.dataset.id));", self.html)

    def test_the_arrow_shows_as_the_message_slides(self):
        self.assertIn('content: "↩"', self.html)
        self.assertIn("opacity: var(--swipe, 0)", self.html)
