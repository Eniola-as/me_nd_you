from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from . import sources
from .models import ActivityDay, Counter

ACTIVE_SESSION_KEY = "insights:active_on"


def bump(date, metric, by=1):
    """Add to a dated counter, creating it if needed (safe under races)."""
    if Counter.objects.filter(date=date, metric=metric).update(value=F("value") + by):
        return
    try:
        with transaction.atomic():
            Counter.objects.create(date=date, metric=metric, value=by)
    except IntegrityError:  # Created at the same moment by another request.
        Counter.objects.filter(date=date, metric=metric).update(value=F("value") + by)


def mark_active(request, today):
    """Note that this signed-in person used the app today, at most once a
    day (a flag in their session stops repeat writes)."""
    if request.session.get(ACTIVE_SESSION_KEY) == today.isoformat():
        return
    ActivityDay.objects.get_or_create(user=request.user, date=today)
    request.session[ACTIVE_SESSION_KEY] = today.isoformat()


def count_signup(value):
    """A sign-up that carried a source from a ?ref= visit."""
    if value is not None:
        bump(timezone.now().date(), f"signups_from:{sources.normalize(value)}")
