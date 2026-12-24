"""Who Knows Who Best's first 240 questions (game migration 0024): the
reviewer's file passes every check, both kinds of space get enough of
them, a friends space never gets a couples question, and reversing removes
exactly these."""

import importlib
from collections import Counter

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase, TransactionTestCase

from chat.tests import make_couple
from couples.models import Couple
from game import who_knows as wk
from game.models import WhoKnowsQuestion
from play.cards import cards_for

PACK2 = importlib.import_module("game.migrations.0025_load_who_knows_pack2")
LOAD = importlib.import_module("game.migrations.0024_load_who_knows_seed")


class FileTests(SimpleTestCase):
    def test_the_file_passes_every_check(self):
        rows = LOAD.rows()
        self.assertEqual(len(rows), LOAD.EXPECTED)
        self.assertEqual(wk.check(rows), [])

    def test_rounds_and_audiences(self):
        rows = LOAD.rows()
        self.assertEqual(Counter(row["round"] for row in rows), {"about": 84, "predict": 78, "rank": 78})
        self.assertEqual(Counter(row["audience"] for row in rows),
                         {"couple_only": 80, "friends_only": 80, "friends_ok": 80})

    def test_the_emoji_options_stay_as_written(self):
        row = next(row for row in LOAD.rows() if row["ref"] == "WK-A-080")
        self.assertEqual(row["options"], ["😂", "💀", "😭", "🙌"])


    def test_the_second_file_passes_with_the_first(self):
        rows = PACK2.rows()
        self.assertEqual(len(rows), PACK2.EXPECTED)
        self.assertEqual(wk.check(rows, minimums={}), [])
        together = LOAD.rows()
        together += rows  # No ref and no question used twice across the two files.
        self.assertEqual(wk.check(together), [])


class BankTests(TestCase):
    def test_every_question_is_there_sweet_and_active(self):
        self.assertEqual(WhoKnowsQuestion.objects.count(), LOAD.EXPECTED + PACK2.EXPECTED)
        self.assertEqual(set(WhoKnowsQuestion.objects.values_list("level", "active")), {("sweet", True)})

    def test_each_kind_of_space_gets_274_and_friends_never_a_couples_one(self):
        couple, _ = make_couple("ann@example.com", "ben@example.com")
        friends, _ = make_couple("cat@example.com", "dan@example.com")
        Couple.objects.filter(pk=friends.pk).update(kind="friends")
        friends.refresh_from_db()
        for space, never in ((couple, "friends_only"), (friends, "couple_only")):
            with self.subTest(kind=space.kind):
                keys = {int(card["key"][2:]) for card in cards_for(space, "who_knows").all()}
                self.assertEqual(len(keys), 274)
                self.assertFalse(WhoKnowsQuestion.objects.filter(pk__in=keys, audience=never).exists())


class LoadMigrationTests(TransactionTestCase):
    serialized_rollback = True

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps.get_model("game", "WhoKnowsQuestion").objects

    def tearDown(self):
        self.migrate([node for node in MigrationExecutor(connection).loader.graph.leaf_nodes()])
        super().tearDown()

    def test_reversing_removes_exactly_these(self):
        WhoKnowsQuestion.objects.create(ref="WK-A-900", round="about", audience="friends_ok", difficulty="easy",
                                        category="Food", text="Added later?", options=["Yes", "No"])
        self.assertEqual(list(self.migrate([("game", "0023_who_knows_question")]).values_list("ref", flat=True)),
                         ["WK-A-900"])
        self.assertEqual(self.migrate([("game", "0024_load_who_knows_seed")]).count(), LOAD.EXPECTED + 1)
        self.assertEqual(self.migrate([("game", "0025_load_who_knows_pack2")]).count(),
                         LOAD.EXPECTED + PACK2.EXPECTED + 1)
        WhoKnowsQuestion.objects.filter(ref="WK-A-900").delete()
