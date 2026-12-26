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
    # Team up's best round; 0 until there is one (a Race-only space has a
    # record too). db_default: the old version still serving during a deploy
    # can still write a record.
    best_round = models.PositiveIntegerField(default=0, db_default=0)
    # Team up's best bet round (round 3, play.games.bet; owner, 2026-12-13):
    # hearts can take it higher, so bet rounds are only compared with bet
    # rounds. best_round keeps rounds 1 and 2.
    best_bet_round = models.PositiveIntegerField(default=0, db_default=0)
    achieved_at = models.DateTimeField(null=True, blank=True)  # When the best round was set.
    # The scoreboard (owner, 2026-12-03; play.games.play_style). Only ever
    # goes up: puzzles solved in both styles, badges earned once
    # ([{"key", "earned_at"}]; null from the old version, read as none), and
    # Race games won by each member's slot, or tied.
    solved = models.PositiveIntegerField(default=0, db_default=0)
    badges = models.JSONField(default=list, null=True, blank=True)
    race_wins_1 = models.PositiveIntegerField(default=0, db_default=0)
    race_wins_2 = models.PositiveIntegerField(default=0, db_default=0)
    race_ties = models.PositiveIntegerField(default=0, db_default=0)

    def badge_list(self):
        return list(self.badges or [])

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
    # Someone asked for a different question that day (once a day, play.daily.swap).
    swapped = models.BooleanField(default=False, db_default=False)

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


class DailyPush(models.Model):
    """One Daily Question push sent to a person (play.daily_push): for the
    cap of 2 a day across all their spaces, counted on their own date, and
    so a reminder is never sent twice. Kept a week."""

    READY, YOUR_TURN = "ready", "your_turn"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=10, choices=[(READY, "Today's question is ready"),
                                                    (YOUR_TURN, "Your turn")])
    local_date = models.DateField()  # The person's own date when it was sent.
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "local_date"], condition=models.Q(kind="ready"),
                                               name="play_one_daily_ready_push_a_day")]
        indexes = [models.Index(fields=["user", "local_date"], name="play_daily_push_cap")]


class DailyHeldTurn(models.Model):
    """A "your turn" push held overnight (22:00-08:00 for the recipient):
    sent by the hourly job from 08:00, or dropped if they've answered."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    day = models.ForeignKey(DailyDay, on_delete=models.CASCADE, related_name="+")
    held_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "day"], name="play_one_held_turn_each")]


class SpaceNote(models.Model):
    """A win one member shared, or a thank-you to the other (play.notes),
    with the other's reply. Encrypted with the chat keys. Not counted, not
    a streak. Goes with its author's account, and with the space."""

    WIN, THANKS = "win", "thanks"
    KINDS = [(WIN, "Win"), (THANKS, "Thank-you")]

    couple = models.ForeignKey("couples.Couple", on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=10, choices=KINDS)
    body = models.TextField()  # Encrypted.
    created_at = models.DateTimeField(auto_now_add=True)
    seen_at = models.DateTimeField(null=True, blank=True)  # When the other member first saw it.
    reply = models.TextField(blank=True, default="")  # Encrypted; the other member's.
    replied_at = models.DateTimeField(null=True, blank=True)
    kept = models.BooleanField(default=False)  # Both had "Save our answers" on.

    class Meta:
        indexes = [models.Index(fields=["couple", "-created_at"], name="play_note_list")]

    def __str__(self):
        return f"{self.get_kind_display()} {self.pk} in {self.couple}"  # Never the text.


class NotePhoto(models.Model):
    """The one picture a win or a thank-you may carry (play.photos):
    encrypted with the chat keys, and gone when its note is."""

    note = models.OneToOneField(SpaceNote, on_delete=models.CASCADE, related_name="photo")
    data = models.BinaryField()  # Encrypted.
    size = models.PositiveIntegerField()  # As stored, for the limits.

    def __str__(self):
        return f"Photo of note {self.note_id}"  # Never the picture.


class SpaceDate(models.Model):
    """A day the two of them want to remember or look forward to
    (play.moments): when they met, a birthday, the next time they're
    together. Its name is encrypted. Either member changes or removes it."""

    couple = models.ForeignKey("couples.Couple", on_delete=models.CASCADE, related_name="dates")
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    name = models.TextField()  # Encrypted.
    date = models.DateField()
    yearly = models.BooleanField(default=False)

    class Meta:
        ordering = ["date", "pk"]

    def __str__(self):
        return f"Date {self.pk} in {self.couple}"  # Never its name.


class SharedDrawing(models.Model):
    """A copy of a Draw & Guess drawing that the person who drew it chose to
    share by link (play.links, 2026-12-26). Anyone with the link can see it
    and guess, for 30 days, or until they take it down or delete their
    account. It holds the drawing and which word it is, nothing else about
    the game; the page never says who drew it."""

    code = models.CharField(max_length=16, unique=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="shared_drawings")
    word = models.CharField(max_length=20)  # The word's key, "d:DR-001".
    strokes = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    def __str__(self):
        return f"Shared drawing {self.pk}"
