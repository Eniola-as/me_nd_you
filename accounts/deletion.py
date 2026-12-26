"""Account deletion and the purge of deleted accounts and closed spaces.

Deleting an account closes it at once: it's made inactive, signed out
everywhere, and its couple space closes for both members. Signing in within
DELETION_GRACE cancels. After that, everything the user wrote is
permanently deleted: their chat messages and reactions, the custom
questions known to be theirs, their consents, memberships (with presence
data) and the account itself. Closed couple spaces are deleted, with
everything in them, CLOSED_SPACE_RETENTION after closing.

There is no background worker: the app purges at most hourly, on the first
request after that (maybe_purge). `manage.py purge_deleted_accounts` can also
be run manually."""

import logging
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from couples import services as couples
from couples.models import CLOSED_SPACE_RETENTION, Couple
from game.models import CustomQuestion
from insights.models import ActivityDay, Trail
from play import links

from .sessions import sign_out_everywhere

logger = logging.getLogger(__name__)

DELETION_GRACE = timedelta(days=7)
LAST_PURGE_KEY = "accounts:last-purge"
PURGE_INTERVAL = 60 * 60  # Seconds. Counted per process, like the rate limits.


def deletion_date(user):
    """When the account will be purged (if still not cancelled)."""
    return user.deletion_requested_at + DELETION_GRACE


def request_deletion(user):
    """Close the account now, and every space it's in (owner, 2026-11-27).
    Returns the spaces this closed."""
    from couples.models import Membership

    with transaction.atomic():
        spaces = [m.couple for m in Membership.objects.active().filter(user=user).select_related("couple")]
        closed = [couples.close_couple(user, space, reason=Couple.CLOSED_BY_ACCOUNT_DELETION) for space in spaces]
        user.is_active = False
        user.deletion_requested_at = timezone.now()
        user.save(update_fields=["is_active", "deletion_requested_at"])
        user.shared_drawings.all().delete()  # Links to their drawings stop at once.
        ActivityDay.objects.filter(user=user).delete()  # Usage counting's days go now (insights).
        Trail.objects.filter(user=user).delete()  # And the screens and buttons they used.
        sign_out_everywhere(user)
    return closed


def is_restorable(user):
    """Deleted by its owner, and still within the 7 days."""
    return (not user.is_active and user.deletion_requested_at is not None
            and timezone.now() < deletion_date(user))


def cancel_deletion(user):
    user.is_active = True
    user.deletion_requested_at = None
    user.save(update_fields=["is_active", "deletion_requested_at"])


def _purge_account(user):
    from couples.notices import notify_partners_of_final_deletion

    notify_partners_of_final_deletion(user)
    # A question outlives its author otherwise (its author link is cleared).
    CustomQuestion.objects.filter(author=user).delete()
    # Everything else goes with the account (cascades): chat messages (and
    # the reactions on them), reactions, consents, memberships with their
    # presence data, and invitations.
    user.delete()


def purge_due(now=None):
    """Permanently delete what's due. Returns how many of each went."""
    now = now or timezone.now()
    accounts = spaces = 0
    due_accounts = get_user_model().objects.filter(
        is_active=False, deletion_requested_at__isnull=False, deletion_requested_at__lte=now - DELETION_GRACE
    )
    for user in due_accounts:
        with transaction.atomic():
            _purge_account(user)
        accounts += 1
    for couple in Couple.objects.filter(closed_at__isnull=False, closed_at__lte=now - CLOSED_SPACE_RETENTION):
        with transaction.atomic():
            # Its custom questions, chat, game rooms, memberships and
            # invitations go with it.
            couple.delete()
        spaces += 1
    # Visits that ran out, with what waited in them: three quick picks made
    # without signing up (couples.starter), an invitation never answered.
    Session.objects.filter(expire_date__lt=now).delete()
    links.delete_old(now)  # Drawings shared by link, 30 days on.
    if accounts or spaces:
        logger.info("Purged %s deleted accounts and %s closed couple spaces.", accounts, spaces)
    return {"accounts": accounts, "couple_spaces": spaces}


def maybe_purge():
    """Purge at most once per PURGE_INTERVAL; never let it break a request."""
    if not cache.add(LAST_PURGE_KEY, True, PURGE_INTERVAL):
        return
    try:
        purge_due()
    except Exception:
        logger.exception("The scheduled purge failed; it will retry after the interval or on a manual run.")
    run_insights_job()


def run_insights_job():
    """The Insights totals and their retention (insights.jobs); never lets
    a failure stop the purge or a request."""
    from insights import jobs

    try:
        jobs.run_due()
    except Exception:
        logger.exception("The Insights job failed; it will retry on the next purge.")
