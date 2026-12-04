"""The 60 explicit rows of the owner's pack 5 (game migrations 0021, the rule, and 0022, the rows; owner,
2026-12-03), loaded now that the both-partner opt-in exists (play.comfort).

- Each row goes to Spicy Only and to Truth or Dare as a truth: 120 cards,
  all Spicy, couples only, never the Daily Question, Questions or a dare.
- The guard (owner's condition, 2026-12-03): an explicit row anywhere else
  stops the load; the database refuses one anywhere else too, so saved
  answers (Questions only) can never hold one.
- They reach a game only while both members have the switch on and the
  space plays at Spicy; never in a friends space.
- Reversing removes exactly these rows. A code-only rollback after this is
  not safe (the old code has no explicit filter): reverse this first."""

import importlib
from collections import Counter
from unittest import mock

from django.apps import apps as django_apps
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from chat.tests import make_couple
from couples.models import Couple, Membership
from game.audience import COUPLE_ONLY
from game.levels import SPICY, SWEET
from game.models import Question
from play.cards import DatabaseCards

LOAD = importlib.import_module("game.migrations.0022_explicit_questions")
EXPLICIT = Question.objects.filter(category="explicit")


class BankTests(TestCase):
    def test_sixty_rows_as_120_cards(self):
        self.assertEqual(len(LOAD.rows()), 60)
        self.assertEqual(Counter(EXPLICIT.values_list("mode", "kind")), {("spicy", ""): 60, ("truth", "truth"): 60})
        self.assertEqual(EXPLICIT.values("text").distinct().count(), 60)

    def test_all_spicy_couples_only_never_daily_questions_or_dares(self):
        self.assertEqual(set(EXPLICIT.values_list("level", "audience")), {(SPICY, COUPLE_ONLY)})
        self.assertFalse(EXPLICIT.exclude(mode__in=["spicy", "truth"]).exists())
        self.assertFalse(EXPLICIT.filter(mode="truth").exclude(kind="truth").exists())


class GuardTests(TestCase):
    def test_an_explicit_row_anywhere_else_stops_the_load(self):
        row = LOAD.rows()[0]
        for change, message in (({"suggested_modes": "questions|spicy"}, "only to Spicy Only"),
                                ({"suggested_modes": "spicy|dare"}, "only to Spicy Only"),
                                ({"level": "sweet"}, "Spicy"), ({"audience": "friends_ok"}, "couples only")):
            with self.subTest(message), mock.patch.object(LOAD, "rows", return_value=[dict(row, **change)]):
                with self.assertRaisesRegex(ValueError, message):
                    LOAD.planned()

    def test_the_database_refuses_one_anywhere_else(self):
        for fields in ({"mode": "questions"}, {"mode": "truth", "kind": "dare"}, {"mode": "mixed", "kind": "truth"},
                       {"mode": "spicy", "level": SWEET}, {"mode": "would"}):
            with self.subTest(fields), self.assertRaises(IntegrityError), transaction.atomic():
                Question.objects.create(**{"text": "An explicit test question?", "category": "explicit",
                                           "level": SPICY, **fields})


class WhoGetsThemTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.couple.memberships.update(comfort=SPICY)
        self.texts = set(EXPLICIT.values_list("text", flat=True))

    def shown(self, couple, mode):
        return self.texts & {c["text"] for c in DatabaseCards(couple, mode).all()}

    def test_none_until_both_turn_it_on(self):
        for mode in ("spicy", "truth", "mixed", "questions"):
            self.assertFalse(self.shown(self.couple, mode), mode)
        Membership.objects.filter(couple=self.couple, user=self.ann).update(explicit_ok=True)
        for mode in ("spicy", "truth", "mixed"):
            self.assertFalse(self.shown(self.couple, mode), mode)

    def test_all_of_them_when_both_have(self):
        self.couple.memberships.update(explicit_ok=True)
        self.assertEqual(len(self.shown(self.couple, "spicy")), 60)
        self.assertEqual(len(self.shown(self.couple, "truth")), 60)
        self.assertFalse(self.shown(self.couple, "questions"))

    def test_never_while_either_keeps_it_sweet(self):
        self.couple.memberships.update(explicit_ok=True)
        Membership.objects.filter(couple=self.couple, user=self.ben).update(comfort=SWEET)
        for mode in ("truth", "mixed", "questions"):
            self.assertFalse(self.shown(self.couple, mode), mode)

    def test_never_in_a_friends_space(self):
        friends, _ = make_couple("cy@example.com", "dee@example.com")
        Couple.objects.filter(pk=friends.pk).update(kind="friends")
        friends.refresh_from_db()
        friends.memberships.update(explicit_ok=True, comfort=SPICY)
        for mode in ("questions", "spicy", "truth", "mixed"):
            self.assertFalse(self.shown(friends, mode), mode)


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
        return {q.pk: (q.text, q.mode, q.kind, q.level, q.audience, q.category)
                for q in apps.get_model("game", "Question").objects.all()}

    def test_reversing_removes_exactly_these_and_nothing_else(self):
        after = self.rows(self.migrate([("game", "0022_explicit_questions")]))
        before = self.rows(self.migrate([("game", "0020_load_question_pack5")]))
        self.assertEqual({pk: row for pk, row in after.items() if row[5] != "explicit"}, before)
        self.assertEqual(len(after) - len(before), 120)
        again = self.rows(self.migrate([("game", "0022_explicit_questions")]))
        self.assertEqual(Counter(row[1] for row in again.values() if row[5] == "explicit"), {"spicy": 60, "truth": 60})

    def test_running_it_twice_adds_nothing(self):
        count = Question.objects.count()
        LOAD.load(django_apps, None)
        self.assertEqual(Question.objects.count(), count)
