"""Old cards read better on screen; the bank itself keeps the owner's words."""

from django.test import TestCase

from chat.tests import make_couple
from game.models import Question
from game.wording import KINDER, LATER_DAILY, NOT_DAILY, shown
from play.cards import cards_for


class WordingTests(TestCase):
    def test_stars_are_written_out(self):
        self.assertEqual(shown("A s*x or S*xual, s**y one"), "A sex or Sexual, sexy one")
        self.assertEqual(shown("Rate it * out of *"), "Rate it * out of *")

    def test_every_reworded_card_is_in_the_bank_and_never_shown_as_it_was(self):
        for text in [*KINDER, *NOT_DAILY, *LATER_DAILY]:
            self.assertTrue(Question.objects.filter(text=text).exists(), text)
        couple, _ = make_couple("ann@example.com", "ben@example.com")
        seen = {card["text"] for mode in ("truth", "challenge", "spicy", "mixed", "would", "questions")
                for card in cards_for(couple, mode).all()}
        self.assertFalse(seen & set(KINDER))
        self.assertTrue(set(KINDER.values()) <= seen)
        self.assertFalse([text for text in seen if "s*x" in text.lower() or "s**y" in text.lower()])
