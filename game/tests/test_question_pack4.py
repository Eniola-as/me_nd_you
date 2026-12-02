"""The owner's question pack 4 (game/data/questions_pack4_hottakes.tsv;
game migration 0019), approved 2026-12-02: 126 opinion and debate
questions about dating, relationships and friendship in general, loaded
into Questions and the Daily Question (stage "any"), friends_ok on purpose.
Nothing dropped; three close pairs kept on purpose."""

import csv
import importlib
from collections import Counter
from unittest import mock

from django.apps import apps as django_apps
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from chat.tests import make_couple
from couples.models import Couple
from game.audience import FRIENDS_OK
from game.levels import SWEET
from game.models import DAILY, Question
from play.cards import DatabaseCards

LOAD = importlib.import_module("game.migrations.0019_load_question_pack4")
with (settings.BASE_DIR / "game" / "data" / "questions_pack4_hottakes.tsv").open(encoding="utf-8", newline="") as _f:
    ROWS = list(csv.DictReader(_f, delimiter="\t", quoting=csv.QUOTE_NONE))
PACK4 = Question.objects.filter(category__in=LOAD.CATEGORIES)


class FileTests(TestCase):
    def test_the_owners_126_rows(self):
        self.assertEqual(len(ROWS), 126)
        self.assertEqual(Counter(r["category"] for r in ROWS),
                         {"hot_take_dating": 94, "hot_take_friendship": 20, "agree_disagree": 12})


class BankTests(TestCase):
    def test_counts(self):
        self.assertEqual(Counter(PACK4.values_list("mode", flat=True)), {"questions": 126, DAILY: 126})

    def test_all_loaded_none_dropped(self):
        for row in ROWS:
            self.assertEqual(set(PACK4.filter(text=row["text"]).values_list("mode", flat=True)),
                             {"questions", DAILY}, row["id"])

    def test_the_three_close_pairs_are_both_kept(self):
        for text in ("Who should apologise first after a fight?",
                     "Who should apologise first after a fight between friends?",
                     'How soon is too soon to say "I love you"?',
                     "Who should make the first move these days?"):
            self.assertTrue(PACK4.filter(text=text).exists(), text)
        self.assertTrue(Question.objects.filter(text='How soon is too soon to say "I like you"?').exists())

    def test_sweet_friends_ok_any_stage_depth_1_and_no_truths(self):
        self.assertEqual(set(PACK4.values_list("level", "audience", "stage", "refreshable")),
                         {(SWEET, FRIENDS_OK, "any", False)})
        self.assertEqual(set(PACK4.filter(mode=DAILY).values_list("depth", flat=True)), {1})
        self.assertFalse(PACK4.exclude(mode=DAILY).filter(depth__isnull=False).exists())

    def test_friends_spaces_get_them(self):
        friends, _ = make_couple("cy@example.com", "dee@example.com")
        Couple.objects.filter(pk=friends.pk).update(kind="friends")
        friends.refresh_from_db()
        texts = {c["text"] for c in DatabaseCards(friends, "questions").all()}
        self.assertIn("Who should make the first move these days?", texts)


class GuardTests(TestCase):
    def test_the_same_row_checks_as_packs_2_and_3(self):
        for change, message in (({"text": '"Quoted?"'}, "quote"), ({"level": "spicy"}, "Spicy"),
                                ({"category": "flirty"}, "category"), ({"stage": "soon"}, "stage")):
            with self.subTest(message), mock.patch.object(LOAD, "read", return_value=[dict(ROWS[0], **change)]):
                with self.assertRaisesRegex(ValueError, message):
                    LOAD.planned()


class LoadMigrationTests(TransactionTestCase):
    serialized_rollback = True

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
        super().tearDown()

    @staticmethod
    def rows(apps):
        return {q.pk: (q.text, q.mode, q.level, q.audience) for q in apps.get_model("game", "Question").objects.all()}

    def test_existing_questions_are_untouched_both_ways(self):
        before = self.rows(self.migrate([("game", "0018_load_question_packs")]))
        after = self.rows(self.migrate([("game", "0019_load_question_pack4")]))
        self.assertEqual({pk: row for pk, row in after.items() if pk in before}, before)
        self.assertEqual(len(after) - len(before), 252)
        self.assertEqual(self.rows(self.migrate([("game", "0018_load_question_packs")])), before)

    def test_running_it_twice_adds_nothing(self):
        count = Question.objects.count()
        LOAD.load_pack(django_apps, None)
        self.assertEqual(Question.objects.count(), count)
