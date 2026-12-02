"""How each card plays (owner, 2026-11-26). In Mixed every card uses its own
mode's mechanic, worked out from stored data, never from the text: the
mode, and for Truth or Dare and Mixed cards the kind. The 250 Mixed bank
cards get their kind from the owner-approved file
game/data/mixed_card_types.tsv (game migration 0013): 93 truths (the
"Truth:" cards and the "Tell me…"/"Describe…" prompts), 50 dares (the
"Dare:" cards and 24 unprefixed actions), 21 challenges and 86 plain
questions (no kind)."""

import csv
import importlib
from collections import Counter
from pathlib import Path
from unittest import mock

from django.apps import apps as global_apps
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from chat.tests import make_couple
from game import card_types
from game.card_types import CHALLENGE, DARE, QUESTION, TRUTH, WOULD
from game.models import CustomQuestion, Question

DATA = Path(settings.BASE_DIR) / "game" / "data" / "mixed_card_types.tsv"
with DATA.open(encoding="utf-8", newline="") as _file:
    ROWS = list(csv.DictReader(_file, delimiter="\t"))
MIGRATION = importlib.import_module("game.migrations.0013_mixed_card_types")
KIND = {QUESTION: "", TRUTH: TRUTH, DARE: DARE, CHALLENGE: CHALLENGE}


class CardTypeTests(TestCase):
    def test_each_mode_plays_its_own_way(self):
        for mode, kind, expected in [
            ("questions", "", QUESTION), ("spicy", "", QUESTION), ("would", "", WOULD),
            ("truth", "truth", TRUTH), ("truth", "dare", DARE), ("challenge", "", CHALLENGE),
            ("mixed", "", QUESTION), ("mixed", "truth", TRUTH), ("mixed", "dare", DARE),
            ("mixed", "challenge", CHALLENGE),
        ]:
            self.assertEqual(card_types.card_type({"mode": mode, "kind": kind}), expected, (mode, kind))

    def test_a_card_without_a_mode_or_kind_is_a_question(self):
        self.assertEqual(card_types.card_type({"key": "q:1", "text": "(This question was removed.)"}), QUESTION)

    def test_never_from_the_text(self):
        self.assertEqual(card_types.card_type({"mode": "mixed", "kind": "", "text": "Dare: Kiss me."}), QUESTION)


class FileTests(TestCase):
    def test_the_file_is_the_owners_250_cards(self):
        self.assertEqual(len(ROWS), 250)
        self.assertEqual(len({row["text"] for row in ROWS}), 250)
        self.assertEqual(Counter(row["type"] for row in ROWS),
                         {TRUTH: 93, QUESTION: 86, DARE: 50, CHALLENGE: 21})

    def test_every_row_is_one_mixed_bank_card(self):
        for row in ROWS:
            self.assertEqual(Question.objects.filter(mode="mixed", text=row["text"]).count(), 1, row["number"])
        self.assertEqual(Question.objects.filter(mode="mixed").count(), 250)


class BankTests(TestCase):
    def test_every_mixed_card_has_its_approved_kind(self):
        for row in ROWS:
            self.assertEqual(Question.objects.get(mode="mixed", text=row["text"]).kind, KIND[row["type"]],
                             row["number"])

    def test_other_modes_are_unchanged(self):
        # Without the owner's question packs (game 0018: they have a category).
        self.assertEqual(Counter(Question.objects.filter(category="").exclude(mode="mixed")
                                 .values_list("mode", "kind")),
                         {("questions", ""): 890, ("truth", "truth"): 479, ("truth", "dare"): 351,
                          ("challenge", ""): 459, ("spicy", ""): 242, ("would", ""): 434})


class KindRuleTests(TestCase):
    def assert_refused(self, model, **fields):
        with self.assertRaises(IntegrityError), transaction.atomic():
            model.objects.create(text="x", **fields)

    def test_mixed_cards_may_be_a_truth_dare_challenge_or_plain_question(self):
        for kind in ("", TRUTH, DARE, CHALLENGE):
            Question.objects.create(text=f"Mixed {kind}", mode="mixed", kind=kind)

    def test_kinds_stay_where_they_belong(self):
        self.assert_refused(Question, mode="truth", kind=CHALLENGE)
        self.assert_refused(Question, mode="truth", kind="")
        self.assert_refused(Question, mode="questions", kind=TRUTH)
        self.assert_refused(Question, mode="challenge", kind=CHALLENGE)
        self.assert_refused(Question, mode="mixed", kind="would")

    def test_the_same_rule_for_custom_questions(self):
        couple, _ = make_couple("ann@example.com")
        CustomQuestion.objects.create(space=couple, text="Ours", mode="mixed", kind=CHALLENGE)
        self.assert_refused(CustomQuestion, space=couple, mode="questions", kind=CHALLENGE)


class MarkKindsTests(TestCase):
    """An edited card simply stays a plain question; the build log says so."""

    def setUp(self):
        Question.objects.filter(mode="mixed").update(kind="")

    def run_step(self):
        with mock.patch("builtins.print") as printed:
            MIGRATION.mark_kinds(global_apps, None)
        return " ".join(str(arg) for call in printed.call_args_list for arg in call.args)

    def test_a_complete_bank_logs_the_count(self):
        self.assertEqual(self.run_step().strip(), "Mixed card types: 164 cards marked, 164 expected.")

    def test_an_edited_card_stays_a_question_and_the_log_says_so(self):
        row = next(row for row in ROWS if row["type"] == DARE)
        card = Question.objects.get(mode="mixed", text=row["text"])
        Question.objects.filter(pk=card.pk).update(text=card.text + " (edited)")
        log = self.run_step()
        self.assertEqual(Question.objects.get(pk=card.pk).kind, "")
        self.assertIn("163 cards marked, 164 expected; any not found play as questions.", log)

    def test_only_mixed_cards_are_marked(self):
        row = next(row for row in ROWS if row["type"] == CHALLENGE)
        other = Question.objects.create(text=row["text"], mode="questions")
        self.run_step()
        self.assertEqual(Question.objects.get(pk=other.pk).kind, "")


class MixedKindsMigrationTests(TransactionTestCase):
    serialized_rollback = True  # Restore the question bank for later tests.
    BEFORE = [("game", "0012_comfort_levels")]
    AFTER = [("game", "0013_mixed_card_types")]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
        super().tearDown()

    def test_marks_the_kinds_and_undoing_clears_only_them(self):
        old = self.migrate(self.BEFORE)
        before = sorted(old.get_model("game", "Question").objects.values_list("pk", "text", "mode", "kind", "level"))
        new = self.migrate(self.AFTER)
        self.assertEqual(new.get_model("game", "Question").objects.filter(mode="mixed").exclude(kind="").count(), 164)
        self.migrate(self.BEFORE)
        self.assertEqual(
            sorted(old.get_model("game", "Question").objects.values_list("pk", "text", "mode", "kind", "level")),
            before)
