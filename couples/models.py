import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from game.levels import LEVELS, SPICY, SWEET

# A couple has exactly these member slots. The database refuses a second
# active member in the same slot, so "at most two members" holds even when
# two people accept invitations at the same moment.
MEMBER_SLOTS = (1, 2)

# A closed couple space, with everything in it, is permanently deleted this
# long after closing. Until then each member can download their data from it
# and an admin can restore it.
CLOSED_SPACE_RETENTION = timedelta(days=30)

# A space's type (owner, 2026-11-27): Couple or Friends. Spaces from before
# are Couple. A person has at most one active Couple space and a few
# Friends spaces; a space never changes type.
COUPLE, FRIENDS = "couple", "friends"
SPACE_KINDS = [(COUPLE, "Couple"), (FRIENDS, "Friends")]


class Couple(models.Model):
    """A private space shared by (at most) two accounts: a Couple space or a
    Friends space. Its random id is the one in every space address."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # db_default too: the old version still serving during a deploy can still
    # create spaces, and they are Couple.
    kind = models.CharField(max_length=10, choices=SPACE_KINDS, default=COUPLE, db_default=COUPLE)
    created_at = models.DateTimeField(auto_now_add=True)
    # Set when a member leaves: the space closes for both. An admin can reopen
    # it (couples.services.reopen_couple) until it's permanently deleted,
    # CLOSED_SPACE_RETENTION after closing.
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Why it closed, kept after the closer's account is deleted (closed_by is
    # cleared then): it decides which closure notice the partner gets.
    CLOSED_BY_LEAVING = "left"
    CLOSED_BY_ACCOUNT_DELETION = "account_deleted"
    # db_default too: code that predates this column (an older migration
    # state, or the old version still serving during a deploy) can still
    # create couples.
    closed_reason = models.CharField(
        max_length=20, blank=True, default="", db_default="",
        choices=[(CLOSED_BY_LEAVING, "A member left"), (CLOSED_BY_ACCOUNT_DELETION, "A member deleted their account")],
    )
    # The time zone that sets this space's day (an IANA name; the day starts
    # at 04:00 there, play.days). "" until known: it's taken from the
    # browser of the person who created the space, and either member can
    # change it in Settings. db_default too, for the old version during a
    # deploy.
    day_zone = models.CharField(max_length=64, blank=True, default="", db_default="")

    @property
    def other_word(self):
        """What a member calls the other one here: "friend" or "partner"."""
        return "friend" if self.kind == FRIENDS else "partner"

    @property
    def noun(self):
        return "friends space" if self.kind == FRIENDS else "couple space"

    def __str__(self):
        return f"Couple {str(self.id)[:8]}{' (closed)' if self.closed_at else ''}"


class MembershipQuerySet(models.QuerySet):
    def active(self):
        return self.filter(left_at__isnull=True)


class Membership(models.Model):
    couple = models.ForeignKey(Couple, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships"
    )
    slot = models.PositiveSmallIntegerField()
    joined_at = models.DateTimeField(auto_now_add=True)
    # Set when a member leaves. Kept rather than deleted, so history stays.
    left_at = models.DateTimeField(null=True, blank=True)
    # When this member pressed OK on the notice that the space closed
    # (couples.notices); it never shows again.
    closure_seen_at = models.DateTimeField(null=True, blank=True)
    # The newest chat message this member has seen: their unread badge, and
    # the partner's "Seen" receipts (owner, 2026-10-29).
    chat_read_up_to = models.BigIntegerField(null=True, blank=True)
    # When this member's last chat connection closed ("Last seen ...").
    last_seen_at = models.DateTimeField(null=True, blank=True)
    # This member's comfort level; the couple plays at the lower of the two
    # (game.levels). Sweet is "Keep it sweet" switched on (owner, 2026-11-28):
    # new members start at Spicy, everything allowed (couples 0011); members
    # from before comfort levels were set to Spicy (couples 0008). A friends
    # space always plays at Sweet whatever this says (play.comfort).
    # db_default too: the old version still serving during a deploy can
    # still add members.
    comfort = models.CharField(max_length=10, choices=LEVELS, default=SPICY, db_default=SPICY)
    # Whether this member has picked their level. A new member of a couple
    # space is asked on day one (owner, 2026-12-24) and has Sweet until they
    # pick; members from before that keep what they had and aren't asked.
    comfort_picked = models.BooleanField(default=True, db_default=True)
    # "Save our answers": Questions answers are kept only while both members
    # have it on (play.history). Off by default; the partner sees it.
    save_answers = models.BooleanField(default=False, db_default=False)
    # "Use my saved Daily answers in Who Knows Who Best" (owner, 2026-12-11):
    # this member's own saved Daily answers may become questions about them
    # (play.who_knows_daily). Off by default; the partner sees it.
    daily_in_quiz = models.BooleanField(default=False, db_default=False)
    # Explicit questions (owner, 2026-12-03): shown only while both members of
    # a couple space have this on and it plays at Spicy (play.comfort). Off
    # by default. Private: the partner never sees it, nor does the admin.
    explicit_ok = models.BooleanField(default=False, db_default=False)
    # What this member told us about the two of them and what they like to
    # talk about (play.taste): each optional and private to them. The space
    # uses only what the two answers add up to, and never says whose it was.
    STAGES = [("", "Rather not say"), ("talking", "Talking"), ("together", "Together")]
    stage = models.CharField(max_length=10, choices=STAGES, blank=True, default="", db_default="")
    topics_more = models.CharField(max_length=200, blank=True, default="", db_default="")  # Comma-separated keys.
    topics_less = models.CharField(max_length=200, blank=True, default="", db_default="")
    # The space's type, copied when joining (a space never changes type), so
    # the database can allow only one active Couple space per person.
    space_kind = models.CharField(max_length=10, choices=SPACE_KINDS, default=COUPLE, db_default=COUPLE)
    # When this member last opened the space: where they land after signing in.
    last_opened_at = models.DateTimeField(null=True, blank=True)

    objects = MembershipQuerySet.as_manager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(slot__in=MEMBER_SLOTS), name="couples_membership_valid_slot"
            ),
            models.UniqueConstraint(
                fields=["couple", "slot"],
                condition=Q(left_at__isnull=True),
                name="couples_membership_one_member_per_slot",
            ),
            # Several spaces per person (owner, 2026-11-27): never twice in
            # one space, and at most one active Couple space.
            models.UniqueConstraint(
                fields=["user", "couple"],
                condition=Q(left_at__isnull=True),
                name="couples_membership_once_per_space",
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(left_at__isnull=True, space_kind=COUPLE),
                name="couples_membership_one_couple_space_per_user",
            ),
        ]

    def __str__(self):
        return f"{self.user} in {self.couple} (slot {self.slot})"


class Invitation(models.Model):
    """A single-use, expiring, revocable invitation to join a couple. Only a
    SHA-256 hash of the token is stored; the token itself is shown once."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    couple = models.ForeignKey(Couple, on_delete=models.CASCADE, related_name="invitations")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    used_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)

    def is_usable(self, now):
        return self.used_at is None and self.revoked_at is None and self.expires_at > now

    def __str__(self):
        return f"Invitation to {self.couple}"


class Picks(models.Model):
    """Three quick picks (couples.starter): one person's three answers, and
    the other's guess at them ("" until they guess). Deleted with the space."""

    couple = models.ForeignKey(Couple, on_delete=models.CASCADE, related_name="picks")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    picks = models.CharField(max_length=10)
    guess = models.CharField(max_length=10, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    guessed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["couple", "author"], name="one_set_of_picks_each")]

    @property
    def guess_is_old(self):
        return bool(self.guessed_at) and self.guessed_at < timezone.now() - timedelta(days=7)

    def __str__(self):
        return f"Three picks in {self.couple}"
