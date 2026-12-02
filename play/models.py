import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from game.levels import LEVELS


class GameRoom(models.Model):
    """The authoritative state of one game for one couple space. Every change
    goes through play.services, which bumps `version` by exactly one."""

    ACTIVE, CLOSED = "active", "closed"
    STATUSES = [(ACTIVE, "Active"), (CLOSED, "Closed")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    couple = models.ForeignKey("couples.Couple", on_delete=models.CASCADE, related_name="game_rooms")
    game = models.CharField(max_length=30)  # A key in play.games.GAMES.
    variant = models.CharField(max_length=20)  # The question mode.
    state = models.JSONField()
    version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=10, choices=STATUSES, default=ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["couple", "game", "variant"],
                condition=Q(status="active"),
                name="play_one_active_room_per_game",
            ),
        ]

    def __str__(self):
        return f"{self.game}/{self.variant} for {self.couple} (v{self.version})"


class RoomEvent(models.Model):
    """Append-only history: one row per committed change."""

    room = models.ForeignKey(GameRoom, on_delete=models.CASCADE, related_name="events")
    version = models.PositiveIntegerField()  # The room version this change produced.
    kind = models.CharField(max_length=30)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    payload = models.JSONField(default=dict, blank=True)
    # The client's id for the request, so a retried request is applied once.
    request_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["room", "version"], name="play_one_event_per_version"),
            models.UniqueConstraint(
                fields=["room", "request_id"],
                condition=Q(request_id__isnull=False),
                name="play_request_applied_once",
            ),
        ]
        ordering = ["room", "version"]


class CoupleMode(models.Model):
    """The game mode a couple is playing: shared by both partners (owner,
    2026-10-29). After the first mode, a change is a request the other
    partner must accept. Every change goes through play.modes, which bumps
    `version` by exactly one."""

    couple = models.OneToOneField("couples.Couple", on_delete=models.CASCADE, primary_key=True,
                                  related_name="game_mode")
    mode = models.CharField(max_length=20)  # A question mode, e.g. "truth".
    version = models.PositiveIntegerField(default=1)
    pending_mode = models.CharField(max_length=20, blank=True, default="")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.couple}: {self.mode}{' (switch requested)' if self.pending_mode else ''}"


class AnswerRecord(models.Model):
    """One revealed Questions card in the couple's saved answer history
    (owner, 2026-11-26; play.history). The question's text is encrypted with
    the chat keys (chat.crypto), as are the answers."""

    couple = models.ForeignKey("couples.Couple", on_delete=models.CASCADE, related_name="answer_records")
    card = models.CharField(max_length=40)  # The card's key, e.g. "q:12".
    question = models.TextField()  # Encrypted: the text as it was shown.
    level = models.CharField(max_length=10, choices=LEVELS)  # The card's level then.
    revealed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["couple", "-revealed_at"], name="play_answer_record_list")]

    def __str__(self):
        return f"Saved answers {self.pk} for {self.couple}"  # Never the text.


class SavedAnswer(models.Model):
    """One partner's answer in a record; deleted with its author's account."""

    record = models.ForeignKey(AnswerRecord, on_delete=models.CASCADE, related_name="answers")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    body = models.TextField()  # Encrypted.

    class Meta:
        constraints = [models.UniqueConstraint(fields=["record", "author"], name="play_one_saved_answer_each")]


class SavedReaction(models.Model):
    """An emoji on a saved answer, as it was when the card moved on."""

    answer = models.ForeignKey(SavedAnswer, on_delete=models.CASCADE, related_name="reactions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    emoji = models.CharField(max_length=32)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["answer", "user"], name="play_one_saved_reaction_each")]


class StyleRecord(models.Model):
    """A space's best Team up round in one game (owner, 2026-11-28): "Your
    best round: 24". One per space and game. Like everything in a space it
    stays while a closed space can be reopened, and goes with the space in
    the purge (accounts.deletion)."""

    space = models.ForeignKey("couples.Couple", on_delete=models.CASCADE, related_name="style_records")
    game = models.CharField(max_length=30)  # A key in play.games.GAMES.
    best_round = models.PositiveIntegerField()
    achieved_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["space", "game"], name="play_one_style_record_per_game")]

    def __str__(self):
        return f"Best {self.game} round in {self.space}: {self.best_round}"


class DailyDay(models.Model):
    """One space day of the Daily Question (docs/DAILY_QUESTION_PLAN.md; the
    day itself is play.days). Kept after its answers are deleted, with no
    answer text: whether and when both answered is the "days connected"
    count. Goes with the space."""

    couple = models.ForeignKey("couples.Couple", on_delete=models.CASCADE, related_name="daily_days")
    date = models.DateField()  # The space day, in the space's time zone.
    # The day's question; kept as None if a question is ever removed.
    question = models.ForeignKey("game.Question", null=True, on_delete=models.SET_NULL, related_name="+")
    opened_at = models.DateTimeField(auto_now_add=True)
    both_answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["couple", "date"], name="play_one_daily_day_per_date")]

    def __str__(self):
        return f"Daily Question {self.date} in {self.couple}"  # Never the text.


class DailyAnswer(models.Model):
    """One person's answer to a day's question, encrypted with the chat keys
    (chat.crypto). Shown to the other only once both have answered;
    deleted with its author's account."""

    day = models.ForeignKey(DailyDay, on_delete=models.CASCADE, related_name="answers")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    body = models.TextField()  # Encrypted.
    answered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["day", "author"], name="play_one_daily_answer_each")]


class DailyReaction(models.Model):
    """An emoji on a revealed Daily Question answer: one per person per answer."""

    answer = models.ForeignKey(DailyAnswer, on_delete=models.CASCADE, related_name="reactions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    emoji = models.CharField(max_length=32)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["answer", "user"], name="play_one_daily_reaction_each")]
