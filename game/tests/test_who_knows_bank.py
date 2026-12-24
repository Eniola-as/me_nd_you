"""Who Knows Who Best, CP1: the question bank (docs/WHO_KNOWS_PLAN.md §5;
the reviewer's format, me_nd_you_review/WHO_KNOWS_TSV_FORMAT.md). A file
is read, checked line by line, and loaded only when every line passes."""

import io
from contextlib import redirect_stdout

from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase

from game import who_knows as wk
from game.models import WhoKnowsQuestion

HEADER = "ref\tround\taudience\tdifficulty\tcategory\ttext\toptions\tnote"

# The three example rows from the reviewer's file, word for word.
EXAMPLES = [
    "WK-A-001\tabout\tfriends_ok\tmedium\tFood\tGo-to order at a buka?\t"
    "Amala and ewedu | Pounded yam and egusi | Jollof and chicken | Something else\t",
    "WK-P-001\tpredict\tfriends_ok\thard\tWhat if\t₦10 million lands in your account. First move?\t"
    "Save it all | Travel | Start a business | Treat family and friends\tclose call on purpose",
    "WK-R-001\trank\tcouple_only\teasy\tUs\tRank these date nights, best first.\t"
    "Dinner out | Movie at home | Owambe together | Long walk and talk\t",
]

# A small fixture: 5 rows per round (CP1 only; the real bank is the reviewer's).
FIXTURE = EXAMPLES + [
    "WK-A-002\tabout\tcouple_only\teasy\tHabits\tFirst thing done after waking up?\tPhone | Pray | Shower\t",
    "WK-A-003\tabout\tfriends_only\thard\tGrowing up\tFavourite cartoon as a child?\tTom and Jerry | Ben 10 | Other\t",
    "WK-A-004\tabout\tfriends_ok\tmedium\tWeekends\tIdeal Saturday morning?\tSleep in | Market run\t",
    "WK-A-005\tabout\tfriends_ok\tmedium\tMoney\tBiggest spend each month?\tFood | Data | Transport | Clothes\t",
    "WK-P-002\tpredict\tfriends_ok\teasy\tFood\tLast meal on earth?\tJollof | Suya | Pepper soup\t",
    "WK-P-003\tpredict\tcouple_only\tmedium\tUs\tYour ideal anniversary?\tTrip away | Dinner | Quiet day in\t",
    "WK-P-004\tpredict\tfriends_only\thard\tFriendship\tA friend borrows money and goes quiet. You?\t"
    "Ask once | Let it go | Ask the group\t",
    "WK-P-005\tpredict\tfriends_ok\tmedium\tTravel\tFree flight tomorrow. Where?\tLondon | Accra | Dubai | Stay home\t",
    "WK-R-002\trank\tfriends_ok\tmedium\tEntertainment\tRank these, favourite first.\t"
    "Afrobeats | Highlife | Gospel | Hip hop\t",
    "WK-R-003\trank\tfriends_only\thard\tWeekends\tRank these Saturday plans.\t"
    "Owambe | Movie night | Sleep | Football\t",
    "WK-R-004\trank\tfriends_ok\teasy\tFood\tRank these snacks.\tPuff-puff | Chin chin | Plantain chips | Meat pie\t",
    "WK-R-005\trank\tfriends_ok\tmedium\tHome\tRank these chores, least hated first.\t"
    "Dishes | Laundry | Sweeping | Cooking\t",
]

NO_MINIMUM = {}  # The fixture is far smaller than the real bank's minimum.


def tsv(*lines, header=HEADER):
    return "\n".join([header, *lines]) + "\n"


def errors_for(*lines, minimums=NO_MINIMUM):
    return wk.check(wk.read(tsv(*lines)), minimums=minimums)


def row(ref="WK-A-009", round_="about", audience="friends_ok", difficulty="medium", category="Food",
        text="Favourite drink?", options="Zobo | Chapman | Water", note=""):
    return "\t".join([ref, round_, audience, difficulty, category, text, options, note])


class ReadTests(SimpleTestCase):
    def test_rows_are_read_with_their_line_numbers_and_options_split(self):
        rows = wk.read(tsv(*EXAMPLES))
        self.assertEqual([r["line"] for r in rows], [2, 3, 4])  # Line 1 is the header.
        self.assertEqual(rows[0]["options"], ["Amala and ewedu", "Pounded yam and egusi", "Jollof and chicken",
                                              "Something else"])
        self.assertEqual(rows[1]["note"], "close call on purpose")
        self.assertEqual(rows[1]["text"], "₦10 million lands in your account. First move?")

    def test_the_reviewers_examples_and_the_fixture_pass(self):
        self.assertEqual(errors_for(*EXAMPLES), [])
        self.assertEqual(errors_for(*FIXTURE), [])

    def test_a_wrong_header_is_refused(self):
        rows_or_error = wk.check(wk.read(tsv(EXAMPLES[0], header="ref\tround\ttext")), minimums=NO_MINIMUM)
        self.assertEqual(rows_or_error, ["line 1: the header must be exactly: " + HEADER.replace("\t", " ⇥ ")])

    def test_a_missing_or_extra_column_is_refused(self):
        self.assertEqual(errors_for(row()[: row().rindex("\t")]), ["line 2: 7 columns, 8 expected"])
        self.assertEqual(errors_for(row() + "\textra"), ["line 2: 9 columns, 8 expected"])

    def test_blank_lines_are_skipped(self):
        self.assertEqual(wk.check(wk.read(tsv(EXAMPLES[0], "", "   ")), minimums=NO_MINIMUM), [])


class CheckTests(SimpleTestCase):
    def test_unknown_values_are_refused(self):
        for line, reason in [
            (row(round_="quiz"), "round 'quiz' isn't one of about, predict, rank"),
            (row(audience="everyone"), "audience 'everyone' isn't one of couple_only, friends_ok, friends_only"),
            (row(difficulty="tricky"), "difficulty 'tricky' isn't one of easy, medium, hard"),
            (row(category="food"), "category 'food' isn't in the list (spelled exactly)"),
        ]:
            with self.subTest(reason):
                self.assertIn(f"line 2: {reason}", errors_for(line))

    def test_the_ref_matches_its_round_and_is_never_used_twice(self):
        self.assertEqual(errors_for(row(ref="WK-P-009")), ["line 2: ref WK-P-009 doesn't match round about (WK-A-…)"])
        self.assertEqual(errors_for(row(ref="WK-A-9")), ["line 2: ref WK-A-9 isn't like WK-A-001"])
        self.assertEqual(errors_for(row(), row(text="Favourite colour?")),
                         ["line 3: ref WK-A-009 is already used on line 2"])

    def test_about_me_never_says_you(self):
        for text in ["Your go-to order?", "What do you eat?", "Coffee or tea for yourself?", "If you're tired?",
                     "Is the last slice yours?", "YOU at a party?"]:
            with self.subTest(text):
                self.assertEqual(errors_for(row(text=text)),
                                 ["line 2: About me questions can't say \"you\" or \"your\""])
        self.assertEqual(errors_for(row(text="Youth club or church choir?")), [])  # Only the whole word.
        self.assertEqual(errors_for(row(ref="WK-P-009", round_="predict", text="Your go-to order?")), [])

    def test_text_is_required_and_short(self):
        self.assertEqual(errors_for(row(text=" ")), ["line 2: the text is empty"])
        self.assertEqual(errors_for(row(text="x" * 121)), ["line 2: the text is 121 characters, at most 120"])
        self.assertEqual(errors_for(row(text="x" * 120)), [])

    def test_option_counts_per_round(self):
        self.assertEqual(errors_for(row(options="Zobo")), ["line 2: about needs 2 to 4 options, not 1"])
        self.assertEqual(errors_for(row(options="A | B | C | D | E")), ["line 2: about needs 2 to 4 options, not 5"])
        self.assertEqual(errors_for(row(ref="WK-P-009", round_="predict", options="A | B | C | D | E")),
                         ["line 2: predict needs 2 to 4 options, not 5"])
        self.assertEqual(errors_for(row(ref="WK-R-009", round_="rank", options="A | B | C")),
                         ["line 2: rank needs exactly 4 options, not 3"])
        self.assertEqual(errors_for(row(ref="WK-R-009", round_="rank", options="A | B | C | D")), [])

    def test_options_are_short_and_different(self):
        self.assertEqual(errors_for(row(options="Zobo | " + "y" * 41)),
                         ["line 2: option 2 is 41 characters, at most 40"])
        self.assertEqual(errors_for(row(options="Zobo | zobo! | Water")),
                         ["line 2: options 1 and 2 are the same"])
        self.assertEqual(errors_for(row(options="Zobo |  | Water")), ["line 2: option 2 is empty"])

    def test_options_with_no_letters_or_numbers_are_compared_as_written(self):
        # WK-A-080 in the reviewer's bank (owner, 2026-12-12): four different emoji.
        self.assertEqual(errors_for(row(options="😂 | 💀 | 😭 | 🙌")), [])
        self.assertEqual(errors_for(row(options="😂 | Zobo | 😂")), ["line 2: options 1 and 3 are the same"])
        self.assertEqual(errors_for(row(options="?! | Zobo | !?")), [])

    def test_an_option_with_nothing_visible_is_empty(self):
        self.assertEqual(errors_for(row(options="Zobo | ​ | Water")), ["line 2: option 2 is empty"])
        self.assertEqual(errors_for(row(options="Zobo |   | Water")), ["line 2: option 2 is empty"])

    def test_a_question_that_repeats_another_is_refused(self):
        self.assertEqual(errors_for(row(), row(ref="WK-A-010", text="favourite  DRINK")),
                         ["line 3: repeats line 2 (WK-A-009)"])
        # Across rounds too: the same question can't be in two rounds.
        self.assertEqual(errors_for(row(), row(ref="WK-P-010", round_="predict", text="Favourite drink?")),
                         ["line 3: repeats line 2 (WK-A-009)"])

    def test_every_problem_is_listed_not_just_the_first(self):
        found = errors_for(row(round_="quiz", difficulty="tricky"), row(ref="WK-A-010", category="food"))
        self.assertEqual(len(found), 3)


class MinimumTests(SimpleTestCase):
    def test_the_minimum_is_four_games_of_each_round(self):
        self.assertEqual(wk.ROUND_MIX, {
            wk.ABOUT: {wk.EASY: 2, wk.MEDIUM: 6, wk.HARD: 2},
            wk.PREDICT: {wk.EASY: 3, wk.MEDIUM: 4, wk.HARD: 3},
            wk.RANK: {wk.EASY: 3, wk.MEDIUM: 4, wk.HARD: 3},
        })
        self.assertEqual(wk.MINIMUMS, {
            wk.ABOUT: {wk.EASY: 8, wk.MEDIUM: 24, wk.HARD: 8},
            wk.PREDICT: {wk.EASY: 12, wk.MEDIUM: 16, wk.HARD: 12},
            wk.RANK: {wk.EASY: 12, wk.MEDIUM: 16, wk.HARD: 12},
        })
        for mix in wk.ROUND_MIX.values():
            self.assertEqual(sum(mix.values()), 10)
            self.assertEqual(sum(wk.POINTS[d] * n for d, n in mix.items()), 20)

    def test_each_kind_of_space_counts_its_own_rows(self):
        minimums = {wk.ABOUT: {wk.MEDIUM: 2}}
        lines = [row(ref="WK-A-001", audience="couple_only", text="One?"),
                 row(ref="WK-A-002", audience="friends_ok", text="Two?"),
                 row(ref="WK-A-003", audience="friends_only", text="Three?")]
        # Couples: couple_only + friends_ok = 2. Friends: friends_only + friends_ok = 2.
        self.assertEqual(wk.check(wk.read(tsv(*lines)), minimums=minimums), [])
        self.assertEqual(wk.check(wk.read(tsv(*lines[1:])), minimums=minimums),
                         ["couples spaces: about medium has 1, at least 2 needed"])
        self.assertEqual(wk.check(wk.read(tsv(lines[0], lines[1])), minimums=minimums),
                         ["friends spaces: about medium has 1, at least 2 needed"])

    def test_the_real_minimum_is_the_default(self):
        found = wk.check(wk.read(tsv(*FIXTURE)))
        self.assertIn("couples spaces: about medium has 3, at least 24 needed", found)
        self.assertIn("friends spaces: rank hard has 1, at least 12 needed", found)


class ModelTests(TestCase):
    def setUp(self):
        WhoKnowsQuestion.objects.all().delete()  # Not the 240 loaded by game 0024.

    def test_a_question_is_sweet_and_active_unless_told_otherwise(self):
        question = WhoKnowsQuestion.objects.create(
            ref="WK-A-001", round=wk.ABOUT, audience="friends_ok", difficulty=wk.MEDIUM, category="Food",
            text="Go-to order at a buka?", options=["Amala", "Jollof"])
        question.refresh_from_db()
        self.assertEqual((question.level, question.active), ("sweet", True))
        self.assertEqual(str(question), "Who Knows question WK-A-001 (about, medium)")  # Never the text.

    def test_a_ref_is_unique(self):
        WhoKnowsQuestion.objects.create(ref="WK-A-001", round=wk.ABOUT, audience="friends_ok",
                                        difficulty=wk.EASY, category="Food", text="One?", options=["A", "B"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            WhoKnowsQuestion.objects.create(ref="WK-A-001", round=wk.ABOUT, audience="friends_ok",
                                            difficulty=wk.EASY, category="Food", text="Two?", options=["A", "B"])


class LoadTests(TestCase):
    def setUp(self):
        WhoKnowsQuestion.objects.all().delete()  # Not the 240 loaded by game 0024.

    def load(self, *lines):
        out = io.StringIO()
        with redirect_stdout(out):
            wk.load(WhoKnowsQuestion, wk.read(tsv(*lines)), minimums=NO_MINIMUM)
        return out.getvalue().strip()

    def test_every_row_is_loaded_as_written(self):
        self.load(*FIXTURE)
        self.assertEqual(WhoKnowsQuestion.objects.count(), 15)
        question = WhoKnowsQuestion.objects.get(ref="WK-R-001")
        self.assertEqual(
            (question.round, question.audience, question.difficulty, question.category, question.text,
             question.options, question.level, question.active),
            ("rank", "couple_only", "easy", "Us", "Rank these date nights, best first.",
             ["Dinner out", "Movie at home", "Owambe together", "Long walk and talk"], "sweet", True))

    def test_the_build_log_shows_the_counts(self):
        self.assertEqual(self.load(*FIXTURE),
                         "Who Knows Who Best: 15 questions (about 5, predict 5, rank 5); 15 added.")

    def test_a_ref_already_there_is_left_as_it_is(self):
        self.load(*FIXTURE)
        self.assertEqual(self.load(*FIXTURE),
                         "Who Knows Who Best: 15 questions (about 5, predict 5, rank 5); 0 added.")

    def test_nothing_is_loaded_when_any_line_fails(self):
        with self.assertRaisesMessage(ValueError, "line 3: difficulty 'tricky'"):
            self.load(EXAMPLES[0], row(difficulty="tricky"))
        self.assertEqual(WhoKnowsQuestion.objects.count(), 0)

    def test_a_shipped_ref_cant_move_to_another_round(self):
        WhoKnowsQuestion.objects.create(ref="WK-A-001", round=wk.PREDICT, audience="friends_ok",
                                        difficulty=wk.EASY, category="Food", text="Old?", options=["A", "B"])
        with self.assertRaisesMessage(ValueError, "line 2: ref WK-A-001 already shipped as a predict question"):
            self.load(EXAMPLES[0])
