"""Emoji Decoder, checkpoint 1: the owner's puzzles (game/data/emoji_puzzles.tsv,
514 puzzles) are in every database, exactly as written, with the counts in
the build log, no hint giving its answer away and no emoji used twice
(whatever the skin tone or variation mark); guesses are compared
without case, accents, punctuation, spaces or a leading a/an/the, and "&"
reads as "and"."""

import csv
import importlib
from pathlib import Path
from unittest import mock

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
        self.assertEqual(len(file), 514)
        counts = {d: sum(r["difficulty"] == d for r in file) for d in (emoji.EASY, emoji.MEDIUM, emoji.HARD)}
        self.assertEqual(counts, {emoji.EASY: 184, emoji.MEDIUM: 218, emoji.HARD: 112})

    def test_no_emoji_is_used_twice_whatever_its_skin_tone_or_variation(self):
        keys = [emoji.emoji_key(row["emoji"]) for row in rows()]
        self.assertEqual(len(keys), len(set(keys)))

    def test_every_puzzle_is_in_the_bank_as_written(self):
        self.assertEqual(EmojiPuzzle.objects.count(), 514)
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
            self.assertEqual(emoji.hint_leaks(puzzle.answer, puzzle.alternatives, puzzle.hint), [], puzzle.emoji)

    def test_spicy_puzzles_are_never_for_friends(self):
        self.assertFalse(EmojiPuzzle.objects.filter(level="spicy", audience="friends_ok").exists())


class MigrationTests(TransactionTestCase):
    serialized_rollback = True

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)

    def tearDown(self):
        # Back to the latest migrations of every app, as the other migration tests do.
        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_it_adds_only_and_running_it_twice_changes_nothing(self):
        self.migrate([("game", "0014_question_audience")])
        self.migrate([("game", "0015_emoji_puzzles")])
        self.assertEqual(EmojiPuzzle.objects.count(), 514)
        migration = importlib.import_module("game.migrations.0015_emoji_puzzles")
        from django.apps import apps
        migration.load_puzzles(apps, None)  # Again: nothing doubles.
        self.assertEqual(EmojiPuzzle.objects.count(), 514)

    def test_the_build_log_shows_the_counts(self):
        from django.apps import apps

        migration = importlib.import_module("game.migrations.0015_emoji_puzzles")
        with mock.patch("builtins.print") as printed:
            migration.load_puzzles(apps, None)
        self.assertEqual(printed.call_args.args[0].strip(),
                         "Emoji puzzles: 514 in the bank (easy 184, medium 218, hard 112); "
                         "514 expected (easy 184, medium 218, hard 112).")

    def test_the_expected_counts_are_fixed_so_a_short_file_shows(self):
        from django.apps import apps

        migration = importlib.import_module("game.migrations.0015_emoji_puzzles")
        with mock.patch.object(migration, "read_rows", return_value=rows()[:3]), \
                mock.patch("builtins.print") as printed:
            migration.load_puzzles(apps, None)
        self.assertIn("514 expected (easy 184, medium 218, hard 112).", printed.call_args.args[0])

    def test_an_emoji_used_twice_stops_the_load_even_with_another_skin_tone(self):
        from django.apps import apps

        migration = importlib.import_module("game.migrations.0015_emoji_puzzles")
        base = rows()[0]
        twice = [{**base, "emoji": "🔥👦🏾", "answer": "First"}, {**base, "emoji": "🔥👦🏿", "answer": "Second"},
                 {**base, "emoji": "☂️", "answer": "Third"}, {**base, "emoji": "☂", "answer": "Fourth"}]
        with mock.patch.object(migration, "read_rows", return_value=twice):
            with self.assertRaisesRegex(ValueError, r"(?s)used twice.*First.*Second.*Third.*Fourth"):
                migration.load_puzzles(apps, None)
        self.assertFalse(EmojiPuzzle.objects.filter(answer__in=["First", "Second"]).exists())  # Nothing loaded.

    def test_a_hint_that_gives_its_answer_away_stops_the_load(self):
        from django.apps import apps

        migration = importlib.import_module("game.migrations.0015_emoji_puzzles")
        leaky = [{**rows()[0], "emoji": "🧪", "answer": "Puff-Puff", "alternatives": "",
                  "hint": "puff puff, sweet and fried"}]
        with mock.patch.object(migration, "read_rows", return_value=leaky):
            with self.assertRaisesRegex(ValueError, "🧪 .*Puff-Puff"):
                migration.load_puzzles(apps, None)
        self.assertFalse(EmojiPuzzle.objects.filter(emoji="🧪").exists())  # Nothing loaded.


class NormaliseTests(SimpleTestCase):
    """Owner, 2026-11-28: lowercase, trim, strip accents, "&" becomes "and",
    a leading a/an/the goes, then every space and punctuation mark goes."""

    def test_case_accents_punctuation_spaces_and_a_leading_article(self):
        for guess in ["the lion king", "THE LION KING!", "  Lion   King ", "Lion-King?", "lion king", "LionKing",
                      "Lion.King", "lion,king"]:
            with self.subTest(guess):
                self.assertEqual(emoji.normalise(guess), "lionking")
        for guess in ["aso ebi", "aso-ebi", "Asoebi", "Aso-Ebi", "asò ebí"]:
            with self.subTest(guess):
                self.assertEqual(emoji.normalise(guess), "asoebi")
        self.assertEqual(emoji.normalise("Jollof Café"), "jollofcafe")
        self.assertEqual(emoji.normalise("Pokémon"), "pokemon")  # An accent inside a word too.
        self.assertEqual(emoji.normalise("Don't stop believin'"), "dontstopbelievin")
        self.assertEqual(emoji.normalise("St. Louis"), "stlouis")
        self.assertEqual(emoji.normalise("A.I."), "ai")  # Full stops join, so "A" isn't an article here.
        self.assertEqual(emoji.normalise("An apple a day"), "appleaday")  # Only at the start.
        self.assertEqual(emoji.normalise("A"), "a")  # A lone article is the whole answer.
        self.assertEqual(emoji.normalise("Theatre"), "theatre")  # A word, not an article.
        self.assertNotEqual(emoji.normalise("Lion Kong"), "lionking")  # No guessing at typos.

    def test_accents_never_matter(self):
        # Owner, 2026-11-28: locked in on its own, whatever the punctuation step does.
        for plain, accented in [("Beyonce", "Beyoncé"), ("cafe", "café"), ("Pokemon", "Pokémon"),
                                ("Naija jollof", "Naìjá jóllóf"), ("creme brulee", "crème brûlée")]:
            with self.subTest(accented):
                self.assertEqual(emoji.normalise(plain), emoji.normalise(accented))
                self.assertIn(emoji.normalise(plain), emoji.accepted(accented, []))
                self.assertIn(emoji.normalise(accented), emoji.accepted(plain, []))
        self.assertEqual(emoji.normalise("Beyoncé"), "beyonce")
        self.assertEqual(emoji.normalise("CAFÉ"), "cafe")  # A capital accented letter too.

    def test_the_same_emoji_whatever_its_skin_tone_or_variation(self):
        self.assertEqual(emoji.emoji_key("🔥👦🏾"), emoji.emoji_key("🔥👦🏿"))
        self.assertEqual(emoji.emoji_key("🔥👦🏾"), emoji.emoji_key("🔥👦"))
        self.assertEqual(emoji.emoji_key("☂️"), emoji.emoji_key("☂"))
        self.assertNotEqual(emoji.emoji_key("🔥👦🏾"), emoji.emoji_key("🚒👦🏾"))

    def test_ampersand_reads_as_and(self):
        for guess in ["Tom & Jerry", "tom and jerry", "Tom&Jerry", "TOM AND JERRY!"]:
            with self.subTest(guess):
                self.assertEqual(emoji.normalise(guess), "tomandjerry")

    def test_the_article_rule_applies_to_the_answer_too(self):
        self.assertIn(emoji.normalise("Matrix"), emoji.accepted("The Matrix", []))
        self.assertIn(emoji.normalise("the matrix"), emoji.accepted("Matrix", []))

    def test_a_hint_may_not_hold_its_answer_or_an_alternative(self):
        self.assertEqual(emoji.hint_leaks("Puff-Puff", [], "Sweet fried dough balls at every party"), [])
        self.assertEqual(emoji.hint_leaks("Aso Ebi", [], "Matching ASO-EBI for the family"), ["Aso Ebi"])
        self.assertEqual(emoji.hint_leaks("Lagos", ["Eko"], "Some call it e k o"), ["Eko"])  # Spaces ignored.
        self.assertEqual(emoji.hint_leaks("The Matrix", [], "Red pill, blue pill: the matrix"), ["The Matrix"])

    def test_points_timers_tries_and_the_hint_cost(self):
        # How they combine (half points, the final puzzle, the 1-point minimum) is the
        # play-style layer's: play/tests/test_play_style.py.
        self.assertEqual(emoji.POINTS, {emoji.EASY: 2, emoji.MEDIUM: 3, emoji.HARD: 4})
        self.assertEqual(emoji.SECONDS, {emoji.EASY: 45, emoji.MEDIUM: 60, emoji.HARD: 75})  # Owner, 2026-11-28.
        self.assertEqual((emoji.RACE_TRIES, emoji.TEAM_TRIES), (3, 5))
        self.assertEqual([emoji.hint_cost(n) for n in (1, 2, 3)], [1, 2, 2])

    def test_the_word_count_comes_from_the_main_answer(self):
        self.assertEqual([emoji.words(a) for a in ("Puff-Puff", "God when?", "The Lion King", "  Lagos  ")],
                         [1, 2, 3, 1])
