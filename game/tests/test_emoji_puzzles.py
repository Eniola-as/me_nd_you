"""Emoji Decoder, checkpoint 1: the owner's puzzles (game/data/emoji_puzzles.tsv,
122 puzzles) are in every database, exactly as written; guesses are compared
without case, accents, punctuation, extra spaces or a leading a/an/the."""

import csv
import importlib
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase, TransactionTestCase

from game import emoji
from game.models import EmojiPuzzle

DATA = Path(settings.BASE_DIR) / "game" / "data" / "emoji_puzzles.tsv"


def rows():
    with DATA.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t"))


class PuzzleBankTests(TestCase):
    def test_the_file_is_the_owners(self):
        file = rows()
        self.assertEqual(len(file), 122)
        counts = {d: sum(r["difficulty"] == d for r in file) for d in (emoji.EASY, emoji.MEDIUM, emoji.HARD)}
        self.assertEqual(counts, {emoji.EASY: 38, emoji.MEDIUM: 45, emoji.HARD: 39})

    def test_every_puzzle_is_in_the_bank_as_written(self):
        self.assertEqual(EmojiPuzzle.objects.count(), 122)
        for row in rows():
            puzzle = EmojiPuzzle.objects.get(emoji=row["emoji"])
            alternatives = [alt.strip() for alt in row["alternatives"].split("|") if alt.strip()]
            self.assertEqual(
                (puzzle.answer, puzzle.alternatives, puzzle.category, puzzle.difficulty, puzzle.hint, puzzle.level,
                 puzzle.audience),
                (row["answer"], alternatives, row["category"], row["difficulty"], row["hint"], row["level"],
                 row["audience"]), row["emoji"])

    def test_no_two_puzzles_share_an_accepted_answer_and_no_hint_gives_its_own_away(self):
        seen = {}
        for puzzle in EmojiPuzzle.objects.all():
            forms = emoji.accepted(puzzle.answer, puzzle.alternatives)
            self.assertTrue(forms)
            for form in forms:
                self.assertNotIn(form, seen, f"{puzzle.emoji} and {seen.get(form)}")
                seen[form] = puzzle.emoji
                if len(form) > 3:
                    self.assertNotIn(f" {form} ", f" {emoji.normalise(puzzle.hint)} ", puzzle.emoji)

    def test_spicy_puzzles_are_never_for_friends(self):
        self.assertFalse(EmojiPuzzle.objects.filter(level="spicy", audience="friends_ok").exists())


class MigrationTests(TransactionTestCase):
    serialized_rollback = True

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)

    def test_it_adds_only_and_running_it_twice_changes_nothing(self):
        self.migrate([("game", "0014_question_audience")])
        self.migrate([("game", "0015_emoji_puzzles")])
        self.assertEqual(EmojiPuzzle.objects.count(), 122)
        migration = importlib.import_module("game.migrations.0015_emoji_puzzles")
        from django.apps import apps
        migration.load_puzzles(apps, None)  # Again: nothing doubles.
        self.assertEqual(EmojiPuzzle.objects.count(), 122)


class NormaliseTests(SimpleTestCase):
    def test_case_accents_punctuation_spaces_and_a_leading_article(self):
        for guess in ["the lion king", "THE LION KING!", "  Lion   King ", "Lion-King?", "lion king"]:
            with self.subTest(guess):
                self.assertEqual(emoji.normalise(guess), "lion king")
        self.assertEqual(emoji.normalise("Jollof Café"), "jollof cafe")
        self.assertEqual(emoji.normalise("Pokémon"), "pokemon")  # An accent inside a word too.
        self.assertEqual(emoji.normalise("An apple a day"), "apple a day")  # Only at the start.
        self.assertNotEqual(emoji.normalise("Lion Kong"), "lion king")  # No guessing at typos.

    def test_points(self):
        self.assertEqual([emoji.points(d, 1, False) for d in (emoji.EASY, emoji.MEDIUM, emoji.HARD)], [2, 3, 4])
        self.assertEqual([emoji.points(d, 1, True) for d in (emoji.EASY, emoji.MEDIUM, emoji.HARD)], [1, 2, 3])
        # From the second round a hint costs 2, but a correct answer always scores at least 1.
        self.assertEqual([emoji.points(d, 2, True) for d in (emoji.EASY, emoji.MEDIUM, emoji.HARD)], [1, 1, 2])
        self.assertEqual(emoji.hint_cost(1), 1)
        self.assertEqual(emoji.hint_cost(5), 2)
