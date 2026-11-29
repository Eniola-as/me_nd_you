from django.conf import settings
from django.db import models

from .audience import AUDIENCES, COUPLE_ONLY
from .emoji import DIFFICULTIES, LABEL as EMOJI_LABEL, MODE as EMOJI_MODE
from .levels import LEVELS, SPICY
from .card_types import MIXED, MIXED_KINDS
from .truth_or_dare import KINDS, MODE as TRUTH_OR_DARE

# Truth or Dare questions are truths or dares. A Mixed card may be a truth,
# dare or challenge, or have no kind (a plain question; game.card_types).
# No other mode has a kind.
KIND_MATCHES_MODE = (
    models.Q(mode=TRUTH_OR_DARE, kind__in=[value for value, _ in KINDS])
    | models.Q(mode=MIXED, kind__in=["", *(value for value, _ in MIXED_KINDS)])
    | (~models.Q(mode__in=[TRUTH_OR_DARE, MIXED]) & models.Q(kind=""))
)


# Admin-added questions
class Question(models.Model):
    MODES = [
        ("questions", "Questions"),
        ("truth", "Truth or Dare"),
        ("challenge", "Challenge"),
        ("spicy", "Spicy Only"),
        ("mixed", "Mixed Mode"),
        ("would", "Would You Rather"),
    ]
    text = models.TextField()
    mode = models.CharField(max_length=20, choices=MODES)
    kind = models.CharField(max_length=10, choices=MIXED_KINDS, blank=True, default="")
    # From the owner-approved classification (game migration 0012). A new
    # question is Spicy until someone marks it Sweet, so nothing unreviewed
    # reaches a Sweet couple.
    level = models.CharField(max_length=10, choices=LEVELS, default=SPICY, db_default=SPICY)
    # From the owner's classification (game migration 0014): friends spaces
    # see only friends_ok questions; a new one is couples only until marked.
    audience = models.CharField(max_length=12, choices=AUDIENCES, default=COUPLE_ONLY, db_default=COUPLE_ONLY)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=KIND_MATCHES_MODE, name="game_question_kind_matches_mode"),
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
PLAY_MODES = [*Question.MODES, (EMOJI_MODE, EMOJI_LABEL)]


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

    def __str__(self):
        return f"Emoji puzzle #{self.pk} ({self.difficulty})"
