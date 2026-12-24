"""Every game explains itself, in plain words, the first time it's opened
(owner, 2026-12-24)."""

from django.test import Client, TestCase

from chat.tests import make_couple
from couples.for_tests import both_pick
from play import howto, modes
from play.models import CoupleMode


class StepsTests(TestCase):
    def test_every_game_on_the_menu_has_three_short_steps(self):
        self.assertEqual(set(howto.STEPS), set(modes.LABELS))
        for mode, steps in howto.STEPS.items():
            with self.subTest(mode):
                self.assertEqual(len(steps), 3)
                for step in steps:
                    self.assertLessEqual(len(step), 140)

    def test_every_games_page_shows_them(self):
        space, (ann, _) = make_couple("ann@example.com", "ben@example.com")
        both_pick(space)
        client = Client()
        client.force_login(ann)
        for mode in howto.STEPS:
            with self.subTest(mode):
                CoupleMode.objects.update_or_create(couple=space, defaults={"mode": mode})  # The game they're both in.
                html = client.get(f"/s/{space.pk}/play/?mode={mode}").content.decode()
                how = html[html.index('id="guide-modal"'):]
                self.assertEqual(how[:how.index("</ol>")].count("<li"), 3)
                self.assertIn("js/how-to.js", html)
                self.assertIn('id="howBtn"', html)  # Again, any time, from the menu.
