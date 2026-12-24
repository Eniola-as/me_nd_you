"""Couple membership and invitation rules. Views call these; they hold every
check, so the rules are the same wherever an action comes from."""

import hashlib
import secrets
from datetime import timedelta

from functools import partial

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from chat.services import notify_chat_closed
from game.levels import SWEET
from play.games import get_game
from play.groups import room_group_name
from play.models import GameRoom

from .access import membership_in
from .models import COUPLE, FRIENDS, MEMBER_SLOTS, Couple, Invitation, Membership

INVITATION_TTL = timedelta(days=7)
# Per person (owner, 2026-11-27): one couple space, and up to five friends spaces.
MAX_FRIENDS_SPACES = 5


class InvitationError(Exception):
    message = "Something went wrong."

    def __str__(self):
        return self.message


class InvalidInvitation(InvitationError):
    # Deliberately the same for unknown, used, expired and revoked tokens.
    message = "This invitation link is invalid or has expired."


class AlreadyInCouple(InvitationError):
    message = "You're already in a couple."


class CoupleFull(InvitationError):
    message = "This space already has two people in it."


class NotInCouple(InvitationError):
    message = "Start or join a couple first."


# Both are "already in a couple"; they say which, for the space page.
class AlreadyMember(AlreadyInCouple):
    message = "You're already in this space."


class SwitchNeedsConfirmation(AlreadyInCouple):
    message = "Tick the box to confirm that you want to close your current space and join this one."


class FriendsLimit(InvitationError):
    message = (f"You're already in {MAX_FRIENDS_SPACES} friends spaces, the most there can be. "
               "Leave one to start or join another.")


class AlreadySharing(InvitationError):
    """One space per pair (owner, 2026-11-27): two people never share both a
    couple and a friends space, or two of either."""

    def __init__(self, name):
        super().__init__(name)
        self.name = name

    def __str__(self):
        return f"You already share a space with {self.name}. Two people can share only one space."


# Where an invitation would take this user (see invitation_for).
JOIN, ALREADY_MEMBER, SWITCH = "join", "already_member", "switch"


def hash_token(raw_token):
    return hashlib.sha256((raw_token or "").encode()).hexdigest()


def partner_in(user, couple):
    """The other active member of this space, if this user is a member."""
    if membership_in(user, couple) is None:
        return None
    other = (
        Membership.objects.active()
        .filter(couple_id=getattr(couple, "pk", couple))
        .exclude(user=user)
        .select_related("user")
        .first()
    )
    return other.user if other else None


def _couple_space(user):
    """This user's active couple-space membership (there is at most one)."""
    return Membership.objects.active().select_related("couple").filter(user=user, space_kind=COUPLE).first()


def _friends_count(user):
    return Membership.objects.active().filter(user=user, space_kind=FRIENDS).count()


def _shares_a_space(user, other):
    """Whether these two people are both active members of some space."""
    theirs = Membership.objects.active().filter(user=other).values("couple_id")
    return Membership.objects.active().filter(user=user, couple_id__in=theirs).exists()


def _lock_people(*users):
    """Serialise every change to these people's spaces, so two requests at
    once can't both pass the limits or the one-space-per-pair rule (row
    locks on PostgreSQL, taken in id order so they can't deadlock; SQLite
    runs one writing transaction at a time anyway)."""
    ids = sorted({user.pk for user in users})
    list(get_user_model().objects.select_for_update().filter(pk__in=ids).order_by("pk").values_list("pk", flat=True))


def _can_join(user, couple, others, switch=False):
    """Check the rules for this user joining this space (whose active members
    are `others`). Returns the couple-space membership the join would close,
    or None. Raises an InvitationError otherwise."""
    for other in others:
        if _shares_a_space(user, other):
            raise AlreadySharing(other.name_in(couple))
    if couple.kind == FRIENDS:
        if _friends_count(user) >= MAX_FRIENDS_SPACES:
            raise FriendsLimit()
        return None  # Joining friends never touches a couple space.
    current = _couple_space(user)
    if current and not switch:
        raise SwitchNeedsConfirmation()
    return current


def _first_level(kind):
    """A new member of a couple space is asked Sweet or Spicy on day one, and
    has Sweet until they pick (owner, 2026-12-24). Friends are never asked."""
    return {} if kind == FRIENDS else {"comfort": SWEET, "comfort_picked": False}


def create_space(user, kind=COUPLE):
    """Start a space of this kind with this user as its first member."""
    with transaction.atomic():
        _lock_people(user)
        if kind == COUPLE and _couple_space(user):
            raise AlreadyInCouple()
        if kind == FRIENDS and _friends_count(user) >= MAX_FRIENDS_SPACES:
            raise FriendsLimit()
        couple = Couple.objects.create(kind=kind)
        try:
            with transaction.atomic():
                Membership.objects.create(couple=couple, user=user, slot=MEMBER_SLOTS[0], space_kind=kind, **_first_level(kind))
        except IntegrityError:  # Joined another couple space at the same moment.
            raise AlreadyInCouple() from None
    return couple


def create_couple(user):
    return create_space(user, COUPLE)


def create_invitation(user, couple):
    """Return a new raw token for this space. Any earlier pending invitation
    is revoked, so only one link works at a time."""
    with transaction.atomic():
        membership = membership_in(user, couple)
        if membership is None:
            raise NotInCouple()
        couple = membership.couple
        if Membership.objects.active().filter(couple=couple).count() >= len(MEMBER_SLOTS):
            raise CoupleFull()
        now = timezone.now()
        _pending(couple).update(revoked_at=now)
        raw_token = secrets.token_urlsafe(32)
        Invitation.objects.create(
            couple=couple,
            created_by=user,
            token_hash=hash_token(raw_token),
            expires_at=now + INVITATION_TTL,
        )
    return raw_token


def revoke_invitations(user, couple):
    membership = membership_in(user, couple)
    if membership is None:
        raise NotInCouple()
    return _pending(membership.couple).update(revoked_at=timezone.now())


def pending_invitation(user, couple):
    membership = membership_in(user, couple)
    if membership is None:
        return None
    return _pending(membership.couple).filter(expires_at__gt=timezone.now()).first()


def _usable_invitation(raw_token, now, lock=False):
    invitations = Invitation.objects.select_related("couple", "created_by")
    if lock:
        # The invitation row only: locking the joined inviter's row here too
        # would take one person's lock before _lock_people takes both in
        # order, and two crossed invitations would deadlock (PostgreSQL).
        invitations = invitations.select_for_update(of=("self",))
    invitation = invitations.filter(token_hash=hash_token(raw_token)).first()
    if invitation is None or not invitation.is_usable(now) or invitation.couple.closed_at:
        raise InvalidInvitation()
    return invitation


def usable_invitation(raw_token):
    """The invitation behind a link that still works, else InvalidInvitation."""
    return _usable_invitation(raw_token, timezone.now())


def invitation_for(user, raw_token):
    """What accepting this invitation would do for this user, without
    changing anything: (JOIN | ALREADY_MEMBER | SWITCH, inviter's name, the
    space's kind). Raises InvalidInvitation, CoupleFull, AlreadySharing or
    FriendsLimit. Only the person holding the token sees this, and only the
    inviter's display name."""
    invitation = _usable_invitation(raw_token, timezone.now())
    couple = invitation.couple
    name = invitation.created_by.name_in(couple)
    if membership_in(user, couple):
        return ALREADY_MEMBER, name, couple.kind
    others = [m.user for m in Membership.objects.active().filter(couple=couple).select_related("user")]
    if len(others) >= len(MEMBER_SLOTS):
        raise CoupleFull()
    current = _can_join(user, couple, others, switch=True)
    return (SWITCH if current else JOIN), name, couple.kind


def invitation_preview(raw_token):
    """(inviter's name, the space's kind) for someone holding the link who
    hasn't signed in yet, so the page can say who invited them. Raises
    InvalidInvitation or CoupleFull; changes nothing."""
    invitation = _usable_invitation(raw_token, timezone.now())
    if Membership.objects.active().filter(couple=invitation.couple).count() >= len(MEMBER_SLOTS):
        raise CoupleFull()
    return invitation.created_by.name_in(invitation.couple), invitation.couple.kind


def redeem_invitation(user, raw_token, switch=False):
    """Add user to the invitation's space, atomically. Each invitation works
    once; a space never gets a third member, and two people never share a
    second space.

    Joining a couple space while in another one needs switch=True (an
    explicit confirmation): the other couple space then closes for both
    members, exactly as leaving does, in the same transaction as the join.
    Friends spaces are never closed by joining anything. Everything is
    checked before anything changes, and if any step fails the whole
    transaction rolls back, so nothing changes. The caller sends the
    closure notices for a closed couple space."""
    now = timezone.now()
    with transaction.atomic():
        invitation = _usable_invitation(raw_token, now, lock=True)
        # Lock the space so two acceptances can't pick the same free slot
        # (PostgreSQL); the slot constraint backs this up on every database.
        couple = Couple.objects.select_for_update().get(pk=invitation.couple_id)
        others = [m.user for m in Membership.objects.active().filter(couple=couple).select_related("user")]
        _lock_people(user, *others)
        if membership_in(user, couple):
            raise AlreadyMember()
        current = _can_join(user, couple, [o for o in others if o.pk != user.pk], switch=switch)
        taken = set(Membership.objects.active().filter(couple=couple).values_list("slot", flat=True))
        free = [slot for slot in MEMBER_SLOTS if slot not in taken]
        if not free:
            raise CoupleFull()

        # Compare-and-set: only one request can mark this invitation used.
        claimed = Invitation.objects.filter(
            pk=invitation.pk, used_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now
        ).update(used_at=now, used_by=user)
        if not claimed:
            raise InvalidInvitation()

        # Only now, with the invitation and a free slot secured, does the
        # other couple space close (a savepoint inside this transaction).
        if current:
            close_couple(user, current.couple)
        _add_member(couple, user, free[0])
    return couple


def _add_member(couple, user, slot):
    try:
        with transaction.atomic():
            Membership.objects.create(couple=couple, user=user, slot=slot, space_kind=couple.kind,
                                      **_first_level(couple.kind))
    except IntegrityError:
        # Lost a race; the outer transaction rolls back the claim (and any
        # closure), so the invitation stays usable.
        raise (AlreadyInCouple() if _couple_space(user) else CoupleFull()) from None


def close_couple(user, couple, reason=Couple.CLOSED_BY_LEAVING):
    """Leave this space: it closes for both members. Both memberships end,
    pending invitations are revoked and game rooms close, in one
    transaction; open game connections are told only after it commits.
    Nothing is deleted now: the space, with everything in it, is deleted
    30 days later (accounts.deletion.purge_due), and until then an admin
    can reopen it. The caller sends the closure notices."""
    now = timezone.now()
    with transaction.atomic():
        membership = membership_in(user, couple)
        if membership is None:
            raise NotInCouple()
        couple = Couple.objects.select_for_update().get(pk=membership.couple_id)
        couple.closed_at, couple.closed_by, couple.closed_reason = now, user, reason
        couple.save(update_fields=["closed_at", "closed_by", "closed_reason"])
        Membership.objects.active().filter(couple=couple).update(left_at=now)
        _pending(couple).update(revoked_at=now)
        rooms = GameRoom.objects.filter(couple=couple, status=GameRoom.ACTIVE)
        room_ids = list(rooms.values_list("pk", flat=True))
        # Private answers are never kept, not even for admin recovery.
        for room in rooms.select_for_update():
            game = get_game(room.game)
            if hasattr(game, "forget_answers"):
                room.state = game.forget_answers(room.state)
                room.save(update_fields=["state"])
        rooms.update(status=GameRoom.CLOSED)
        for room_id in room_ids:
            transaction.on_commit(partial(notify_room_closed, room_id))
        # Messages stay in the database, hidden from everyone, and come back
        # if an admin reopens the couple; open chats close now.
        transaction.on_commit(partial(notify_chat_closed, couple.pk))
    return couple


def reopen_couple(couple):
    """Admin recovery: reopen a closed space and restore the memberships
    that the closure ended, except for anyone it would now break the rules
    for (in another couple space since, at the friends-space limit, or now
    sharing another space with the other member).
    Returns the users restored. Game rooms start fresh when next played;
    custom questions were never removed."""
    with transaction.atomic():
        couple = Couple.objects.select_for_update().get(pk=couple.pk)
        if couple.closed_at is None:
            return []
        restored = []
        ended = list(Membership.objects.filter(couple=couple, left_at=couple.closed_at).select_related("user"))
        _lock_people(*[m.user for m in ended])
        for membership in ended:
            user = membership.user
            others = [m.user for m in ended if m.user_id != user.pk]
            if couple.kind == COUPLE and _couple_space(user):
                continue  # In another couple space since; leave them there.
            if couple.kind == FRIENDS and _friends_count(user) >= MAX_FRIENDS_SPACES:
                continue
            if any(_shares_a_space(user, other) for other in others):
                continue
            membership.left_at = None
            membership.save(update_fields=["left_at"])
            restored.append(membership.user)
        if restored:  # Nobody back: it stays closed (never an open space with no one in it).
            couple.closed_at, couple.closed_by, couple.closed_reason = None, None, ""
            couple.save(update_fields=["closed_at", "closed_by", "closed_reason"])
    return restored


def notify_room_closed(room_id):
    layer = get_channel_layer()
    if layer is not None:
        async_to_sync(layer.group_send)(room_group_name(room_id), {"type": "room.closed"})


def _pending(couple):
    return Invitation.objects.filter(couple=couple, used_at__isnull=True, revoked_at__isnull=True)
