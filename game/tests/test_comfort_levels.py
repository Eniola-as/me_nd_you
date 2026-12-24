"""Comfort levels in the data (game migration 0012, couples 0008): every
bank question has a level from the owner-approved classification
(game/data/sweet_spicy_classification.tsv, 700 Sweet) or, for the 1,038
imported in 0011, Sweet. Existing members keep playing at Spicy; new members
start at Sweet. Existing custom questions have no level until the couple
reviews them, and count as Spicy until then. Undoing it removes only the new
fields."""

import csv
import importlib
from collections import Counter
from pathlib import Path
from unittest import mock

from django.apps import apps as global_apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from couples import services as couples
from couples.models import Membership
from game import levels
from game.audience import COUPLE_ONLY
from game.models import CustomQuestion, Question

DATA = Path(settings.BASE_DIR) / "game" / "data" / "sweet_spicy_classification.tsv"
with DATA.open(encoding="utf-8", newline="") as _file:
    ROWS = list(csv.DictReader(_file, delimiter="\t"))
NEW = Path(settings.BASE_DIR) / "game" / "data" / "me_and_you_new_questions.tsv"
with NEW.open(encoding="utf-8", newline="") as _file:
    IMPORTED = [row for row in csv.DictReader(_file, delimiter="\t") if row["number"] not in {"397", "398"}]
BEFORE = [("game", "0011_new_questions"), ("couples", "0007_couple_closed_reason")]
AFTER = [("game", "0012_comfort_levels"), ("couples", "0008_membership_comfort")]
MIGRATION = importlib.import_module("game.migrations.0012_comfort_levels")


def bank_key(row):
    """The classification writes the 150 dares as mode "truth (dare)"."""
    if row["mode"] == "truth (dare)":
        return ("truth", "dare", row["text"])
    return (row["mode"], None, row["text"])


def find(row):
    mode, kind, text = bank_key(row)
    found = Question.objects.filter(mode=mode, text=text)
    return found.filter(kind=kind) if kind else found


class LevelRulesTests(TestCase):
    def test_the_couple_plays_at_the_lower_setting(self):
        self.assertEqual(levels.lowest([levels.SPICY, levels.SWEET]), levels.SWEET)
        self.assertEqual(levels.lowest([levels.SPICY, levels.SPICY]), levels.SPICY)
        self.assertEqual(levels.lowest([levels.SPICY]), levels.SPICY)

    def test_no_settings_means_sweet(self):
        self.assertEqual(levels.lowest([]), levels.SWEET)

    def test_each_level_allows_itself_and_below(self):
        self.assertEqual(levels.allowed(levels.SWEET), [levels.SWEET])
        self.assertEqual(levels.allowed(levels.SPICY), [levels.SWEET, levels.SPICY])


class ClassificationFileTests(TestCase):
    def test_the_file_is_the_owners_2067_rows(self):
        self.assertEqual(len(ROWS), 2067)
        self.assertEqual(len({row["id"] for row in ROWS}), 2067)
        self.assertEqual(Counter(row["level"] for row in ROWS), {"Sweet": 700, "Spicy": 1367})

    def test_every_row_is_one_bank_question(self):
        for row in ROWS:
            self.assertEqual(find(row).count(), 1, row["id"])


class BankLevelTests(TestCase):
    def test_every_classified_question_has_its_approved_level(self):
        for row in ROWS:
            self.assertEqual(find(row).get().level, row["level"].lower(), row["id"])

    def test_the_imported_questions_are_all_sweet(self):
        for row in IMPORTED:
            # Mixed cards got their kinds later (game 0013), so not by kind.
            question = Question.objects.get(text=row["text"], mode=row["mode"])
            self.assertEqual(question.level, levels.SWEET, row["number"])

    def test_the_bank_totals(self):
        # The bank before the owner's question packs (game 0018: category set).
        self.assertEqual(Counter(Question.objects.filter(category="").values_list("level", flat=True)),
                         {levels.SWEET: 700 + 1038, levels.SPICY: 1367})

    def test_a_new_bank_question_is_spicy_unless_marked(self):
        self.assertEqual(Question(text="x", mode="questions").level, levels.SPICY)

    def test_a_custom_question_has_no_level_unless_given_one(self):
        self.assertIsNone(CustomQuestion(text="x", mode="questions").level)


class MemberSettingTests(TestCase):
    def test_new_members_of_a_couple_space_are_asked_and_have_sweet_until_they_pick(self):
        # Owner, 2026-12-24 (2026-11-28: everything allowed by default).
        users = [get_user_model().objects.create_user(email=e, password="a-long-passphrase-1")
                 for e in ("ann@example.com", "ben@example.com")]
        couple = couples.create_couple(users[0])
        couples.redeem_invitation(users[1], couples.create_invitation(users[0], couple))
        self.assertEqual(set(Membership.objects.filter(couple=couple).values_list("comfort", "comfort_picked")),
                         {(levels.SWEET, False)})
        friends = couples.create_space(users[0], "friends")
        self.assertTrue(Membership.objects.get(couple=friends).comfort_picked)  # Never asked.

    def test_the_database_default_is_spicy_too(self):
        # For rows added by code that doesn't set it (the old version during a deploy).
        field = Membership._meta.get_field("comfort")
        self.assertEqual((field.default, getattr(field.db_default, "value", field.db_default)),
                         (levels.SPICY, levels.SPICY))


class MarkSweetTests(TestCase):
    """When the bank differs (say, an admin edited a question), the data step
    only ever errs towards Spicy: the level belongs to the exact text."""

    def setUp(self):
        # The bank as it was when 0012 ran: before the owner's packs (game
        # 0018), before audiences (game 0014; and a Spicy question can't be
        # for friends, game 0017), and before game 0013 gave Mixed cards
        # their kinds.
        Question.objects.exclude(category="").delete()
        Question.objects.update(level=levels.SPICY, audience=COUPLE_ONLY)
        Question.objects.filter(mode="mixed").update(kind="")

    def run_step(self):
        with mock.patch("builtins.print") as printed:
            MIGRATION.mark_sweet(global_apps, None)
        return " ".join(str(arg) for call in printed.call_args_list for arg in call.args)

    def test_an_edited_question_stays_spicy_and_the_build_log_says_so(self):
        edited = find(next(row for row in ROWS if row["level"] == "Sweet")).get()
        Question.objects.filter(pk=edited.pk).update(text=edited.text + " (edited)")
        log = self.run_step()
        self.assertEqual(Question.objects.get(pk=edited.pk).level, levels.SPICY)
        self.assertEqual(Question.objects.filter(level=levels.SWEET).count(), 1737)
        self.assertIn("1737 questions marked Sweet, 1738 expected; any not found stay Spicy.", log)

    def test_an_exact_copy_of_a_sweet_question_is_sweet_too(self):
        original = find(next(row for row in ROWS if row["level"] == "Sweet")).get()
        copy = Question.objects.create(text=original.text, mode=original.mode, kind=original.kind)
        self.run_step()
        self.assertEqual(Question.objects.get(pk=copy.pk).level, levels.SWEET)

    def test_the_same_text_in_another_mode_is_not_marked(self):
        original = find(next(row for row in ROWS if row["level"] == "Sweet" and row["mode"] == "questions")).get()
        other = Question.objects.create(text=original.text, mode="spicy")
        self.run_step()
        self.assertEqual(Question.objects.get(pk=other.pk).level, levels.SPICY)

    def test_a_complete_bank_logs_the_count_for_the_build_log(self):
        self.assertEqual(self.run_step().strip(), "Comfort levels: 1738 questions marked Sweet, 1738 expected.")
        self.assertEqual(Question.objects.filter(level=levels.SWEET).count(), 1738)


class ComfortMigrationTests(TransactionTestCase):
    serialized_rollback = True  # Restore the question bank for later tests.

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
        super().tearDown()

    @staticmethod
    def columns(table):
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT * FROM {table} WHERE 1 = 0")
            return {column[0] for column in cursor.description}

    def test_existing_data_keeps_playing_as_before_and_undoing_removes_only_the_fields(self):
        old = self.migrate(BEFORE)
        user = get_user_model().objects.create_user(email="ann@example.com", password="a-long-passphrase-1")
        couple = old.get_model("couples", "Couple").objects.create()
        old.get_model("couples", "Membership").objects.create(couple=couple, user_id=user.pk, slot=1)
        old.get_model("game", "CustomQuestion").objects.create(space=couple, text="Ours", mode="questions")
        before = sorted(old.get_model("game", "Question").objects.values_list("pk", "text", "mode", "kind"))

        new = self.migrate(AFTER)
        self.assertEqual(list(new.get_model("couples", "Membership").objects.values_list("comfort", flat=True)),
                         [levels.SPICY])
        self.assertEqual(list(new.get_model("game", "CustomQuestion").objects.values_list("level", flat=True)),
                         [None])
        questions = new.get_model("game", "Question").objects
        self.assertEqual(sorted(questions.values_list("pk", "text", "mode", "kind")), before)
        self.assertEqual(questions.filter(level=levels.SWEET).count(), 1738)

        self.migrate(BEFORE)
        self.assertNotIn("level", self.columns("game_question"))
        self.assertNotIn("level", self.columns("game_customquestion"))
        self.assertNotIn("comfort", self.columns("couples_membership"))
        self.assertEqual(sorted(old.get_model("game", "Question").objects.values_list("pk", "text", "mode", "kind")),
                         before)
        self.assertEqual(old.get_model("couples", "Membership").objects.count(), 1)
        self.assertEqual(old.get_model("game", "CustomQuestion").objects.count(), 1)

    def test_a_member_added_by_code_that_predates_the_field_starts_at_sweet(self):
        """During a deploy the old version keeps serving after the build has
        migrated: its inserts get the database default."""
        self.migrate(AFTER)
        old = MigrationExecutor(connection).loader.project_state(BEFORE).apps  # Models without the field.
        user = get_user_model().objects.create_user(email="old@example.com", password="a-long-passphrase-1")
        couple = old.get_model("couples", "Couple").objects.create()
        old.get_model("couples", "Membership").objects.create(couple=couple, user_id=user.pk, slot=1)
        # Only this column: later migrations add others that don't exist yet here.
        self.assertEqual(Membership.objects.values_list("comfort", flat=True).get(user_id=user.pk), levels.SWEET)
