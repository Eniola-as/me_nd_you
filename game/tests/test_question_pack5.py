"""The owner's question pack 5 (game/data/questions_pack5_intimacy.tsv;
game migration 0020), approved 2026-12-02: couple-only intimacy questions
and dares in Questions, Spicy Only and Truth or Dare. #124 and #53 are
dropped (owner's duplicate review); the 60 "explicit" rows are held back
until the both-partner opt-in exists. Never in the Daily Question or a
friends space. Real quotation marks are kept as text."""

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
from game.audience import COUPLE_ONLY
from game.levels import SPICY, SWEET
from game.models import DAILY, Question
from play.cards import DatabaseCards

LOAD = importlib.import_module("game.migrations.0020_load_question_pack5")
with (settings.BASE_DIR / "game" / "data" / "questions_pack5_intimacy.tsv").open(encoding="utf-8", newline="") as _f:
    ROWS = list(csv.DictReader(_f, delimiter="\t", quoting=csv.QUOTE_NONE))
# What game 0020 loaded: the explicit rows come in game 0022 (test_question_pack5_explicit).
PACK5 = Question.objects.filter(category__in=LOAD.CATEGORIES - LOAD.HELD_BACK)
BY_ID = {r["id"]: r for r in ROWS}


class FileTests(TestCase):
    def test_the_owners_192_rows(self):
        self.assertEqual(len(ROWS), 192)
        self.assertEqual(Counter(r["category"] for r in ROWS),
                         {"touch": 40, "anticipation": 43, "bold_desire": 31, "explicit": 60, "touch_dare": 9,
                          "spicy_dare": 9})


class BankTests(TestCase):
    def test_counts_per_mode_and_kind(self):
        self.assertEqual(Counter(PACK5.values_list("mode", "kind")),
                         {("questions", ""): 40, ("spicy", ""): 81, ("truth", "truth"): 113, ("truth", "dare"): 17})
        self.assertEqual(Counter(PACK5.filter(mode="truth").values_list("kind", "level")),
                         {("truth", SWEET): 40, ("truth", SPICY): 73, ("dare", SWEET): 9, ("dare", SPICY): 8})

    def test_dropped_and_held_back_rows_are_not_loaded(self):
        for ident in ("124", "53"):
            self.assertFalse(PACK5.filter(text=BY_ID[ident]["text"]).exists(), ident)
        self.assertFalse([row for row in LOAD.planned() if row["category"] == "explicit"])  # 0020 skips them.
        self.assertEqual(sum(r["category"] == "explicit" for r in ROWS), 60)  # Still in the file, for 0021.

    def test_the_three_kept_close_pairs(self):
        for ident in ("26", "12", "72"):
            self.assertTrue(PACK5.filter(text=BY_ID[ident]["text"]).exists(), ident)

    def test_real_quotation_marks_are_kept(self):
        for text in ('What\'s a perfect "come here" moment you\'d love me to create?',
                     'What\'s the best way to get you from "tired" to "come here"?',
                     'What\'s a "yes", a "maybe" and a "no" for you right now?'):
            self.assertTrue(PACK5.filter(text=text).exists(), text)

    def test_couples_only_never_daily_never_friends(self):
        self.assertEqual(set(PACK5.values_list("audience", flat=True)), {COUPLE_ONLY})
        self.assertFalse(PACK5.filter(mode=DAILY).exists())
        friends, _ = make_couple("cy@example.com", "dee@example.com")
        Couple.objects.filter(pk=friends.pk).update(kind="friends")
        friends.refresh_from_db()
        texts = set(PACK5.values_list("text", flat=True))
        for mode in ("questions", "spicy", "truth", "mixed"):
            self.assertFalse(texts & {c["text"] for c in DatabaseCards(friends, mode).all()}, mode)

    def test_spicy_dares_are_dares_and_plain_spicy_only_cards(self):
        dare = BY_ID["127"]["text"]  # "Give me a slow kiss on the neck."
        self.assertEqual(set(PACK5.filter(text=dare).values_list("mode", "kind")), {("truth", "dare"), ("spicy", "")})

    def test_a_couple_at_spicy_gets_them(self):
        couple, _ = make_couple("ann@example.com", "ben@example.com")
        couple.memberships.update(comfort=SPICY)
        self.assertIn(BY_ID["127"]["text"], {c["text"] for c in DatabaseCards(couple, "truth").all()})


class GuardTests(TestCase):
    def test_bad_rows_stop_the_load(self):
        for change, message in (({"text": '"Quoted?"'}, "quote"), ({"audience": "friends_ok"}, "couples only"),
                                ({"suggested_modes": "questions|daily"}, "Daily"),
                                ({"suggested_modes": "karaoke"}, "unknown mode"), ({"category": "x"}, "category")):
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
        return {q.pk: (q.text, q.mode, q.kind, q.level, q.audience)
                for q in apps.get_model("game", "Question").objects.all()}

    def test_existing_questions_are_untouched_both_ways(self):
        before = self.rows(self.migrate([("game", "0019_load_question_pack4")]))
        after = self.rows(self.migrate([("game", "0020_load_question_pack5")]))
        self.assertEqual({pk: row for pk, row in after.items() if pk in before}, before)
        self.assertEqual(len(after) - len(before), 40 + 81 + 113 + 17)
        self.assertEqual(self.rows(self.migrate([("game", "0019_load_question_pack4")])), before)

    def test_running_it_twice_adds_nothing(self):
        count = Question.objects.count()
        LOAD.load_pack(django_apps, None)
        self.assertEqual(Question.objects.count(), count)
