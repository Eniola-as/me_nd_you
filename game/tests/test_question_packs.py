"""The owner's question packs (game/data/questions_pack2.tsv and
questions_pack3_research.tsv; game migration 0018), owner 2026-12-02:

- Loaded into Questions, the Daily Question and Spicy Only; not Truth or
  Dare yet. The 64 rows of question_packs_dropped.tsv (the approved
  duplicate review) are left out.
- category, stage and refreshable are stored. Pack 2 #481 is couple-only;
  pack 3's friendship rows are for friends spaces only.
- Guards: no Spicy question can be for friends, or in the Daily Question
  (database constraints); the load refuses a text that starts or ends with
  a quote character or holds doubled quotes ("").
- Until Phase 5, the Daily Question picks only stage "any" questions;
  Questions mode uses every stage."""

import csv
import datetime
import importlib
from collections import Counter
from unittest import mock

from django.apps import apps as django_apps
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from chat.tests import make_couple
from couples.models import Couple
from game.audience import COUPLE_ONLY, FRIENDS_OK, FRIENDS_ONLY
from game.levels import SPICY, SWEET
from game.models import DAILY, EmojiPuzzle, Question
from play import daily
from play.cards import DatabaseCards

DATA = settings.BASE_DIR / "game" / "data"
LOAD = importlib.import_module("game.migrations.0018_load_question_packs")


def read(name):
    with (DATA / name).open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))


PACK2, PACK3 = read("questions_pack2.tsv"), read("questions_pack3_research.tsv")
DROPPED = {(r["pack"], r["id"]) for r in read("question_packs_dropped.tsv")}
PACK4_CATEGORIES = ("hot_take_dating", "hot_take_friendship", "agree_disagree")  # game 0019, its own tests.
PACK5_CATEGORIES = ("touch", "anticipation", "bold_desire", "explicit", "touch_dare", "spicy_dare")  # game 0020.
LOADED = (Question.objects.exclude(category="").exclude(category__in=PACK4_CATEGORIES)
          .exclude(category__in=PACK5_CATEGORIES))  # Packs 2 and 3.


class FileTests(TestCase):
    def test_the_owners_files(self):
        self.assertEqual((len(PACK2), len(PACK3)), (974, 270))
        self.assertEqual(len(DROPPED), 64)
        self.assertEqual(Counter(pack for pack, _ in DROPPED), {"pack2": 54, "pack3": 10})

    def test_no_quote_escaping_left(self):
        for row in PACK2 + PACK3:
            self.assertEqual(LOAD.quote_problem(row["text"]), None, row["id"])
        self.assertIn('What\'s the most "me" thing I do?', [r["text"] for r in PACK2])


class QuoteCheckTests(TestCase):
    def test_refused(self):
        for text in ('"Wrapped in quotes?"', "'Quoted?'", "Ends with a quote\"", "A “curly” start“",
                     "“Curly start?", 'What\'s the most ""me"" thing?'):
            with self.subTest(text):
                self.assertIsNotNone(LOAD.quote_problem(text))

    def test_allowed(self):
        for text in ('What\'s the most "me" thing I do?', "What's your favourite word?"):
            self.assertIsNone(LOAD.quote_problem(text))

    def test_a_bad_row_stops_the_load(self):
        bad = dict(PACK2[0], text='"What\'s a song you\'d play on repeat?"')
        with mock.patch.object(LOAD, "read", return_value=[("pack2", bad)]):
            with self.assertRaisesRegex(ValueError, "pack2 #1: .*quote"):
                LOAD.planned()

    def test_other_bad_rows_stop_it_too(self):
        cases = [(dict(PACK2[0], level="spicy"), "Spicy .*friends"),
                 (dict(PACK2[0], level="spicy", audience="couple_only"), "Spicy .*Daily"),
                 (dict(PACK2[0], depth="4"), "depth"), (dict(PACK2[0], stage="soon"), "stage"),
                 (dict(PACK2[0], audience="everyone"), "audience"), (dict(PACK2[0], text="  "), "empty"),
                 (dict(PACK2[0], suggested_modes="questions|karaoke"), "mode")]
        for row, message in cases:
            with self.subTest(message), mock.patch.object(LOAD, "read", return_value=[("pack2", row)]):
                with self.assertRaisesRegex(ValueError, message):
                    LOAD.planned()


class BankTests(TestCase):
    def test_counts_per_mode(self):
        self.assertEqual(Counter(LOADED.values_list("mode", flat=True)),
                         {"questions": 1053, "daily": 1053, "spicy": 127})

    def test_no_truths_yet(self):
        self.assertFalse(LOADED.filter(mode="truth").exists())

    def test_dropped_rows_are_not_loaded(self):
        packs = {"pack2": {r["id"]: r for r in PACK2}, "pack3": {r["id"]: r for r in PACK3}}
        for pack, ident in DROPPED:
            text = packs[pack][ident]["text"]
            self.assertFalse(LOADED.filter(text=text, category=packs[pack][ident]["category"]).exists(), text)

    def test_fields_are_stored(self):
        row = next(r for r in PACK3 if r["refreshable"] == "yes" and ("pack3", r["id"]) not in DROPPED)
        for q in LOADED.filter(text=row["text"]):
            self.assertEqual((q.category, q.stage, q.refreshable, q.level), (row["category"], row["stage"], True, SWEET))
        self.assertEqual(LOADED.filter(mode=DAILY, refreshable=True).count(), 55)
        self.assertFalse(Question.objects.filter(category="").exclude(stage="").exists())

    def test_only_daily_rows_have_a_depth(self):
        self.assertFalse(LOADED.exclude(mode=DAILY).filter(depth__isnull=False).exists())
        self.assertFalse(LOADED.filter(mode=DAILY, depth__isnull=True).exists())

    def test_481_is_for_couples_and_friendship_rows_for_friends_only(self):
        self.assertEqual(set(LOADED.filter(text="What do you think love should feel like?")
                             .values_list("audience", flat=True)), {COUPLE_ONLY})
        friendship = LOADED.filter(category="friendship")
        self.assertTrue(friendship.exists())
        self.assertEqual(set(friendship.values_list("audience", flat=True)), {FRIENDS_ONLY})
        self.assertFalse(LOADED.exclude(category="friendship").filter(audience=FRIENDS_ONLY).exists())

    def test_spicy_rows_are_couple_only_and_never_daily(self):
        self.assertEqual(set(LOADED.filter(level=SPICY).values_list("mode", "audience")), {("spicy", COUPLE_ONLY)})


class PinnedCountTests(TestCase):
    """The loaded counts, pinned (owner, 2026-12-02), so no later change can
    drop questions without this failing."""

    def test_per_mode(self):
        # Packs 2 and 3 (game 0018).
        self.assertEqual(LOADED.filter(mode="questions").count(), 1053)
        self.assertEqual(LOADED.filter(mode=DAILY).count(), 1053)
        self.assertEqual(LOADED.filter(mode="spicy").count(), 127)
        # With packs 4 and 5 (game 0019, 0020) and pack 5's explicit rows (game
        # 0022, 60 in Spicy Only and 60 truths): every pack question.
        packs = Question.objects.exclude(category="")
        self.assertEqual(Counter(packs.values_list("mode", flat=True)),
                         {"questions": 1179 + 40, DAILY: 1179, "spicy": 127 + 81 + 60, "truth": 113 + 17 + 60})

    def test_daily_eligible_under_stage_any(self):
        daily_any = Question.objects.filter(mode=DAILY, stage="any", level=SWEET)
        self.assertEqual(daily_any.count(), 657 + 126)  # Packs 2-3, and pack 4.
        self.assertEqual(Counter(daily_any.values_list("depth", flat=True)), {1: 487 + 126, 2: 126, 3: 44})

    def test_friends_only(self):
        # 19 friendship rows in pack 3; the approved review drops 2 (#249, an
        # exact copy of a live question; #253, a same-meaning one), so 17 are
        # loaded, each in Questions and the Daily Question.
        self.assertEqual(sum(r["category"] == "friendship" for r in PACK3), 19)
        self.assertEqual({("pack3", "249"), ("pack3", "253")},
                         {key for key in DROPPED if key[0] == "pack3"
                          and next(r for r in PACK3 if r["id"] == key[1])["category"] == "friendship"})
        friends_only = Question.objects.filter(audience=FRIENDS_ONLY)
        self.assertEqual(friends_only.values("text").distinct().count(), 17)
        self.assertEqual(Counter(friends_only.values_list("mode", flat=True)), {"questions": 17, DAILY: 17})


class GuardTests(TestCase):
    def test_no_spicy_question_can_be_for_friends(self):
        for audience in (FRIENDS_OK, FRIENDS_ONLY):
            with self.subTest(audience), self.assertRaises(IntegrityError), transaction.atomic():
                Question.objects.create(text="Spicy for friends?", mode="spicy", level=SPICY, audience=audience)

    def test_no_spicy_question_can_be_daily(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Question.objects.create(text="Spicy day?", mode=DAILY, depth=1, level=SPICY, audience=COUPLE_ONLY)

    def test_no_spicy_puzzle_can_be_for_friends(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            EmojiPuzzle.objects.create(emoji="🔥🔥🔥", answer="hot", category="x", difficulty="easy", hint="h",
                                       level=SPICY, audience=FRIENDS_OK)


class WhoGetsWhatTests(TestCase):
    def setUp(self):
        self.couple, _ = make_couple("ann@example.com", "ben@example.com")
        self.couple.memberships.update(comfort=SWEET)
        self.friends, _ = make_couple("cy@example.com", "dee@example.com")
        Couple.objects.filter(pk=self.friends.pk).update(kind="friends")
        self.friends.refresh_from_db()

    def test_friends_only_rows_reach_friends_spaces_and_not_couples(self):
        text = LOADED.filter(audience=FRIENDS_ONLY, mode="questions").first().text
        self.assertIn(text, [c["text"] for c in DatabaseCards(self.friends, "questions").all()])
        self.assertNotIn(text, [c["text"] for c in DatabaseCards(self.couple, "questions").all()])
        self.assertNotIn(text, [c["text"] for c in DatabaseCards(self.couple, "mixed").all()])

    def test_questions_mode_uses_every_stage(self):
        texts = {c["text"] for c in DatabaseCards(self.couple, "questions").all()}
        for stage in ("any", "talking", "together"):
            sample = LOADED.filter(mode="questions", stage=stage, level=SWEET).first()
            self.assertIn(sample.text, texts, stage)


class DailyStageTests(TestCase):
    """Until Phase 5 knows a couple's stage, the Daily Question picks only
    questions for any stage."""

    def test_daily_picks_only_stage_any(self):
        couple, _ = make_couple("ann@example.com", "ben@example.com")
        Couple.objects.filter(pk=couple.pk).update(day_zone="Africa/Lagos")
        couple.refresh_from_db()
        noon = datetime.datetime(2026, 12, 2, 11, 0, tzinfo=datetime.timezone.utc)
        picked = [daily.open_today(couple, now=noon + datetime.timedelta(days=n)).question for n in range(40)]
        self.assertEqual({q.stage for q in picked}, {"any"})

    def test_a_space_never_gets_another_stage_even_when_any_runs_out(self):
        couple, _ = make_couple("ann@example.com", "ben@example.com")
        Question.objects.filter(mode=DAILY, stage="any").delete()  # Only "talking"/"together" left.
        self.assertTrue(Question.objects.filter(mode=DAILY).exists())
        noon = datetime.datetime(2026, 12, 2, 11, 0, tzinfo=datetime.timezone.utc)
        self.assertIsNone(daily.open_today(couple, now=noon))

    def test_friends_spaces_get_friends_only_daily_rows_too(self):
        friends, _ = make_couple("cy@example.com", "dee@example.com")
        Couple.objects.filter(pk=friends.pk).update(kind="friends")
        friends.refresh_from_db()
        pool = daily._pool(friends)
        self.assertTrue(pool.filter(audience=FRIENDS_ONLY).exists())
        self.assertFalse(pool.filter(audience=COUPLE_ONLY).exists())
        couple, _ = make_couple("e@example.com", "f@example.com")
        self.assertFalse(daily._pool(couple).filter(audience=FRIENDS_ONLY).exists())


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
        before = self.rows(self.migrate([("game", "0017_question_pack_fields")]))
        after = self.rows(self.migrate([("game", "0018_load_question_packs")]))
        self.assertEqual({pk: row for pk, row in after.items() if pk in before}, before)
        self.assertEqual(len(after) - len(before), 1053 + 1053 + 127)
        self.assertEqual(self.rows(self.migrate([("game", "0017_question_pack_fields")])), before)

    def test_running_it_twice_adds_nothing(self):
        count = Question.objects.count()
        LOAD.load_packs(django_apps, None)
        self.assertEqual(Question.objects.count(), count)
