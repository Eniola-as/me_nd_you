"""People's and spaces' time zones (play.days; docs/DAILY_QUESTION_PLAN.md
§2). Pages send the browser's zone while either is unknown; a known zone
is changed only from Settings."""

from django.contrib.auth import get_user_model
from django.db import transaction

from couples.models import MEMBER_SLOTS, Couple, Membership
from play.days import clean_zone

ZONE_ERROR = "Choose a time zone from the list."


class ZoneError(ValueError):
    pass


def _clean(zone):
    cleaned = clean_zone(zone)
    if cleaned is None:
        raise ZoneError(ZONE_ERROR)
    return cleaned


def _created_spaces_without_zone(user):
    """Open spaces this person created (and is still in) whose zone isn't set."""
    created = Membership.objects.active().filter(user=user, slot=MEMBER_SLOTS[0]).values("couple_id")
    return Couple.objects.filter(pk__in=created, closed_at__isnull=True, day_zone="")


def needs_capture(user):
    """Whether pages should send this person's browser zone."""
    if not getattr(user, "is_authenticated", False):
        return False
    return not user.time_zone or _created_spaces_without_zone(user).exists()


def capture(user, zone):
    """The browser's zone fills in what isn't known yet: the person's own, and
    that of each open space they created. Nothing known is changed."""
    zone = _clean(zone)
    if not user.time_zone:
        get_user_model().objects.filter(pk=user.pk, time_zone="").update(time_zone=zone)
        user.time_zone = zone
    _created_spaces_without_zone(user).update(day_zone=zone)


def set_own(user, zone):
    """From Settings: this person's zone."""
    user.time_zone = _clean(zone)
    user.save(update_fields=["time_zone"])


def set_space(couple, zone, by):
    """From a space's Settings, by either member: the zone of its day. The
    other member gets an in-app notice of a change, never a push."""
    from notifications import services as notifications

    zone = _clean(zone)
    with transaction.atomic():
        changed = Couple.objects.filter(pk=couple.pk).exclude(day_zone=zone).update(day_zone=zone)
        couple.day_zone = zone
        if changed:
            notifications.day_zone_changed(by, couple)
