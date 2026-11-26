import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q

from game.levels import LEVELS, SWEET

# A couple has exactly these member slots. The database refuses a second
# active member in the same slot, so "at most two members" holds even when
# two people accept invitations at the same moment.
MEMBER_SLOTS = (1, 2)

# A closed couple space, with everything in it, is permanently deleted this
# long after closing. Until then each member can download their data from it
# and an admin can restore it.
CLOSED_SPACE_RETENTION = timedelta(days=30)


class Couple(models.Model):
    """A private space shared by (at most) two accounts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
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
    # The newest chat message this member has seen: their unread badge, and
    # the partner's "Seen" receipts (owner, 2026-10-29).
    chat_read_up_to = models.BigIntegerField(null=True, blank=True)
    # When this member's last chat connection closed ("Last seen ...").
    last_seen_at = models.DateTimeField(null=True, blank=True)
    # This member's comfort level; the couple plays at the lower of the two
    # (game.levels). New members start at Sweet; members from before comfort
    # levels were set to Spicy, so their games didn't change (couples 0008).
    # db_default too: the old version still serving during a deploy can
    # still add members.
    comfort = models.CharField(max_length=10, choices=LEVELS, default=SWEET, db_default=SWEET)
    # "Save our answers": Questions answers are kept only while both members
    # have it on (play.history). Off by default; the partner sees it.
    save_answers = models.BooleanField(default=False, db_default=False)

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
            # The "one active couple per user" rule for now. Allowing more
            # later means dropping this constraint in a migration.
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(left_at__isnull=True),
                name="couples_membership_one_active_couple_per_user",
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
