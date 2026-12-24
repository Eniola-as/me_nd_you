from django.conf import settings
from django.db import models

from .audience import AUDIENCES, COUPLE_ONLY
from .emoji import DIFFICULTIES, LABEL as EMOJI_LABEL, MODE as EMOJI_MODE
from .levels import LEVELS, SPICY, SWEET
from .card_types import MIXED, MIXED_KINDS
from .truth_or_dare import KINDS, MODE as TRUTH_OR_DARE
from .drawing import LABEL as DRAW_LABEL, MODE as DRAW_MODE
from .wavelength import LABEL as WAVE_LABEL, MODE as WAVE_MODE
from .who_knows import LABEL as WHO_KNOWS_LABEL, MODE as WHO_KNOWS_MODE, BANK_CHOICES as WHO_KNOWS_ROUNDS

# Truth or Dare questions are truths or dares. A Mixed card may be a truth,
# dare or challenge, or have no kind (a plain question; game.card_types).
# No other mode has a kind.
KIND_MATCHES_MODE = (
    models.Q(mode=TRUTH_OR_DARE, kind__in=[value for value, _ in KINDS])
    | models.Q(mode=MIXED, kind__in=["", *(value for value, _ in MIXED_KINDS)])
    | (~models.Q(mode__in=[TRUTH_OR_DARE, MIXED]) & models.Q(kind=""))
)

# The Daily Question's own set (docs/DAILY_QUESTION_PLAN.md §7): bank
# questions, but not a play mode, so never in a game, in Mixed or among a
# custom question's modes. Only they have a depth: 1 to start with, 2 and 3
# unlock as a space answers more days.
DAILY = "daily"
DEPTHS = [(1, "Light"), (2, "Personal"), (3, "Deep")]
DEPTH_MATCHES_MODE = (
    # isnull too: a CHECK lets NULL through, and the comparisons are NULL then.
    # A range, not "IN (1, 2, 3)": Django's SQLite introspection splits a
    # table's SQL on commas and breaks on an IN list in a constraint.
    models.Q(mode=DAILY, depth__isnull=False, depth__gte=DEPTHS[0][0], depth__lte=DEPTHS[-1][0])
    | (~models.Q(mode=DAILY) & models.Q(depth__isnull=True))
)

# Owner, 2026-12-02: a Spicy question (or emoji puzzle) is only ever for
# couples, and never in the Daily Question. Written without IN lists (see
# DEPTH_MATCHES_MODE).
SPICY_ONLY_FOR_COUPLES = ~models.Q(level=SPICY) | models.Q(audience=COUPLE_ONLY)
DAILY_IS_SWEET = ~models.Q(mode=DAILY) | models.Q(level=SWEET)
# Owner, 2026-12-03: an explicit question (pack 5's "explicit" rows, game
# 0021) is only ever Spicy, for couples, in Spicy Only or a truth in Truth or
# Dare: never in Questions (whose answers can be saved), a dare, Mixed or the
# Daily Question. play.cards shows them only when both members opted in.
EXPLICIT = "explicit"
EXPLICIT_ONLY_SPICY_ONLY_OR_TRUTHS = ~models.Q(category=EXPLICIT) | (
    models.Q(level=SPICY) & models.Q(audience=COUPLE_ONLY)
    & (models.Q(mode="spicy", kind="") | models.Q(mode="truth", kind="truth"))
)

# The stage of a relationship a question suits (the owner's question packs,
# game 0018); "" for questions from before. Phase 5 will know a couple's
# stage; until then the Daily Question takes only ANY_STAGE ones.
ANY_STAGE = "any"
STAGES = [(ANY_STAGE, "Any stage"), ("talking", "Talking stage"), ("together", "Together")]


# Admin-added questions
class Question(models.Model):
    # The play modes. DAILY is a question set of its own, not among them.
    MODES = [
        ("questions", "Questions"),
        ("truth", "Truth or Dare"),
        ("challenge", "Challenge"),
        ("spicy", "Spicy Only"),
        ("mixed", "Mixed Mode"),
        ("would", "Would You Rather"),
    ]
    SETS = [*MODES, (DAILY, "Daily Question")]
    text = models.TextField()
    mode = models.CharField(max_length=20, choices=SETS)
    kind = models.CharField(max_length=10, choices=MIXED_KINDS, blank=True, default="")
    # From the owner-approved classification (game migration 0012). A new
    # question is Spicy until someone marks it Sweet, so nothing unreviewed
    # reaches a Sweet couple.
    level = models.CharField(max_length=10, choices=LEVELS, default=SPICY, db_default=SPICY)
    # From the owner's classification (game migration 0014): friends spaces
    # see only friends_ok questions; a new one is couples only until marked.
    audience = models.CharField(max_length=12, choices=AUDIENCES, default=COUPLE_ONLY, db_default=COUPLE_ONLY)
    # Daily questions only (DEPTHS); null for every other question.
    depth = models.PositiveSmallIntegerField(choices=DEPTHS, null=True, blank=True)
    # From the owner's question packs (game 0018); blank for older questions.
    # Stored now, used from Phase 5 (stage) and by the Daily Question's
    # repeats (refreshable: answers change over time, so it may come back).
    category = models.CharField(max_length=40, blank=True, default="", db_default="")
    stage = models.CharField(max_length=10, choices=STAGES, blank=True, default="", db_default="")
    refreshable = models.BooleanField(default=False, db_default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=KIND_MATCHES_MODE, name="game_question_kind_matches_mode"),
            models.CheckConstraint(condition=DEPTH_MATCHES_MODE, name="game_question_depth_only_daily"),
            models.CheckConstraint(condition=SPICY_ONLY_FOR_COUPLES, name="game_question_spicy_only_for_couples"),
            models.CheckConstraint(condition=DAILY_IS_SWEET, name="game_question_daily_is_sweet"),
            models.CheckConstraint(condition=EXPLICIT_ONLY_SPICY_ONLY_OR_TRUTHS,
                                   name="game_question_explicit_only_spicy_or_truths"),
        ]

    def __str__(self):
        return f"[{self.mode}{'/' + self.kind if self.kind else ''}] {self.text[:50]}"


# Questions a couple adds to their own space
class CustomQuestion(models.Model):
    space = models.ForeignKey(
        "couples.Couple", on_delete=models.CASCADE, related_name="custom_questions",
    )
    text = models.TextField()
    mode = models.CharField(max_length=20, choices=Question.MODES)
    kind = models.CharField(max_length=10, choices=MIXED_KINDS, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    # Who added it, recorded from the pre-launch release on; older questions
    # have none. Used for "Download my data" and account deletion.
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Chosen by whoever adds it. None: added before comfort levels and not
    # reviewed by the couple yet; it counts as Spicy until then.
    level = models.CharField(max_length=10, choices=LEVELS, null=True, blank=True, default=None)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=KIND_MATCHES_MODE, name="game_customquestion_kind_matches_mode"),
        ]

    def __str__(self):
        # Never the text: this label appears across the admin (lists, delete
        # confirmations, its history log), and custom questions can be intimate.
        return f"Custom question #{self.pk} ({self.mode})"


# The play modes: the question modes, and Emoji Decoder, which has puzzles
# instead of questions (game.emoji).
PLAY_MODES = [*Question.MODES, (EMOJI_MODE, EMOJI_LABEL), (WHO_KNOWS_MODE, WHO_KNOWS_LABEL),
              (WAVE_MODE, WAVE_LABEL), ("truths", "Two Truths and a Lie"), ("ayo", "Ayo"), (DRAW_MODE, DRAW_LABEL)]


class EmojiPuzzle(models.Model):
    """One Emoji Decoder puzzle, from the owner's file (game migration 0015).
    The answer and hint never reach a player before they may see them
    (play.games.EmojiDecoderGame)."""

    emoji = models.CharField(max_length=64, unique=True)
    answer = models.CharField(max_length=120)
    # Other accepted answers, as written; guesses are compared normalised.
    alternatives = models.JSONField(default=list, blank=True)
    category = models.CharField(max_length=40)
    difficulty = models.CharField(max_length=10, choices=DIFFICULTIES)
    hint = models.CharField(max_length=200)
    # Like questions: Spicy and couples only unless marked otherwise.
    level = models.CharField(max_length=10, choices=LEVELS, default=SPICY, db_default=SPICY)
    audience = models.CharField(max_length=12, choices=AUDIENCES, default=COUPLE_ONLY, db_default=COUPLE_ONLY)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=SPICY_ONLY_FOR_COUPLES, name="game_emojipuzzle_spicy_only_for_couples"),
        ]

    def __str__(self):
        return f"Emoji puzzle #{self.pk} ({self.difficulty})"


class WhoKnowsQuestion(models.Model):
    """One Who Knows Who Best question (docs/WHO_KNOWS_PLAN.md §5), loaded
    from the reviewer's file by game.who_knows.load. Players tap one of its
    options (About me, Predict My Answer) or put all four in order (Rank It)."""

    ref = models.CharField(max_length=12, unique=True)  # "WK-A-001": never reused or renumbered.
    round = models.CharField(max_length=10, choices=WHO_KNOWS_ROUNDS)
    audience = models.CharField(max_length=12, choices=AUDIENCES)
    difficulty = models.CharField(max_length=10, choices=DIFFICULTIES)
    category = models.CharField(max_length=40)
    text = models.CharField(max_length=200)
    options = models.JSONField()  # The options as written, in the file's order.
    # Sweet only in v1 (owner, 2026-12-11); a Spicy pack can come later.
    level = models.CharField(max_length=10, choices=LEVELS, default=SWEET, db_default=SWEET)
    active = models.BooleanField(default=True, db_default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=SPICY_ONLY_FOR_COUPLES,
                                   name="game_whoknowsquestion_spicy_only_for_couples"),
        ]

    def __str__(self):
        return f"Who Knows question {self.ref} ({self.round}, {self.difficulty})"  # Never the text.
