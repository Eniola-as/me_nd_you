"""The closure notices. When a couple space closes, its members get an email
and see a notice in the app until they press OK or it's permanently deleted.

The closure notice is neutral: never who closed it, why, the partner's name,
or anything that was in the space. That holds when a member deletes their
account too, because the deletion can still be cancelled for 7 days. Only
when it becomes final (the purge) is the other partner told that their
partner deleted their account (approved 2026-10-29). The one deleting gets
only their account-deletion email. No notice ever names the partner."""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.emails import send_soon

from .models import CLOSED_SPACE_RETENTION, FRIENDS, Couple, Membership

DOWNLOAD_PATH = "/accounts/profile/#download"


def deleted_after(couple):
    return couple.closed_at + CLOSED_SPACE_RETENTION


def _context(couple, link):
    return {"date": deleted_after(couple), "link": link, "contact_email": settings.PRIVACY_CONTACT_EMAIL,
            "friends": couple.kind == FRIENDS}


def _send(user, template, context):
    if settings.EMAIL_ENABLED:
        send_soon(user, template, context)


def _ended_memberships(couple):
    return Membership.objects.filter(couple=couple, left_at=couple.closed_at).select_related("user")


def send_closure_notices(request, couple):
    """The neutral email to each member whose membership the closure ended
    (except someone deleting their account: their own email covers it)."""
    if couple is None or couple.closed_at is None:
        return
    context = _context(couple, request.build_absolute_uri(DOWNLOAD_PATH))
    for membership in _ended_memberships(couple):
        deleting = couple.closed_reason == Couple.CLOSED_BY_ACCOUNT_DELETION and couple.closed_by_id == membership.user_id
        if not deleting:
            _send(membership.user, "couple_closed", context)


def notify_partners_of_final_deletion(user):
    """Called when a deleted account is purged: tell the partner in each
    space it closed (and that isn't deleted yet) that the deletion is final.
    Sent after the purge commits."""
    couples = Couple.objects.filter(closed_by=user, closed_reason=Couple.CLOSED_BY_ACCOUNT_DELETION,
                                    closed_at__isnull=False)
    notices = [
        (membership.user, _context(couple, settings.SITE_URL + DOWNLOAD_PATH))
        for couple in couples
        for membership in _ended_memberships(couple).exclude(user=user)
    ]
    for partner, context in notices:
        transaction.on_commit(lambda partner=partner, context=context: _send(partner, "partner_account_deleted", context))


def _closed_memberships(user):
    return Membership.objects.filter(user=user, couple__closed_at__gt=timezone.now() - CLOSED_SPACE_RETENTION,
                                     closure_seen_at__isnull=True)


def closure_notice_for(user):
    """The in-app notice for a space of this user's that closed less than
    30 days ago, until they press OK on it, or None. A space nobody else was
    ever in, closed by this user, gets none: there's nothing to restore."""
    for membership in _closed_memberships(user).select_related("couple").order_by("-couple__closed_at"):
        couple = membership.couple
        by_me = couple.closed_by_id == user.pk
        if by_me and not Membership.objects.filter(couple=couple).exclude(user=user).exists():
            continue
        return {
            "id": couple.pk,
            "date": deleted_after(couple),
            "friends": couple.kind == FRIENDS,
            # They joined another couple space, which closed this one (a person
            # is in one at a time). Told only to them: for the other person
            # the notice stays neutral.
            "by_joining": by_me and _joined_another(user, couple),
            # Final only once the deleted account is gone (closed_by is then
            # cleared); while it can be cancelled, the notice stays neutral.
            "partner_deleted_account": couple.closed_reason == Couple.CLOSED_BY_ACCOUNT_DELETION
            and couple.closed_by_id is None,
        }
    return None


def _joined_another(user, closed):
    """Whether this user's move into another couple space closed this one:
    both happen in one transaction (couples.services.redeem_invitation)."""
    return closed.kind != FRIENDS and Membership.objects.filter(
        user=user, space_kind=closed.kind, joined_at__gte=closed.closed_at,
        joined_at__lt=closed.closed_at + timedelta(minutes=1)).exclude(couple=closed).exists()


def closure_seen(user, couple_id):
    """This user pressed OK on the notice for this closed space."""
    try:
        _closed_memberships(user).filter(couple_id=couple_id).update(closure_seen_at=timezone.now())
    except ValidationError:  # Not a space's id.
        pass
