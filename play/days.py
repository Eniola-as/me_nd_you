"""What "one day" means for the Daily Question (docs/DAILY_QUESTION_PLAN.md
§2, owner 2026-12-01).

Every space has one day, in one time zone (Couple.day_zone), that starts at
04:00 there, so a late-night answer still counts for "today". Each day's
question stays open until 04:00 two space days later: players far apart, or
who answer late, are never locked out, and at most two days are open at once.

Each person also has their own zone (User.time_zone). It sets only their
notification times, never the space's day.

Zones are IANA names ("Africa/Lagos"). An unknown or empty one counts as UTC.
"""

from datetime import datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

DAY_START = time(4)
OPEN_FOR_DAYS = 2
UTC = "UTC"
MAX_ZONE_LENGTH = 64


@lru_cache(maxsize=1)
def _zones():
    """Every known zone name, by its lowercase form."""
    return {name.lower(): name for name in available_timezones() if len(name) <= MAX_ZONE_LENGTH}


def clean_zone(name):
    """The proper spelling of a known zone name (any case, spaces around it
    ignored), else None."""
    if not isinstance(name, str):
        return None
    return _zones().get(name.strip().lower())


def is_valid_zone(name):
    """Exactly a known zone name, as spelled in the zone database."""
    return clean_zone(name) == name and name is not None


def zone_choices():
    """Every zone name, sorted, for the Settings lists."""
    return sorted(_zones().values())


def _tz(name):
    return ZoneInfo(clean_zone(name) or UTC)


def zone_label(name):
    """How a zone is named on pages: its city ("Lagos", "Port of Spain")."""
    name = clean_zone(name) or UTC
    return name.rsplit("/", 1)[-1].replace("_", " ")


def _aware(now):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("A time with its time zone is needed.")
    return now


def day_of(zone, now):
    """The space day (a date) that `now` falls in."""
    local = _aware(now).astimezone(_tz(zone))
    # Wall-clock arithmetic: before 04:00 local time is still the day before.
    day = local.date()
    return day if local.time() >= DAY_START else day - timedelta(days=1)


def starts_at(zone, day):
    """When this space day starts: 04:00 local time, as a UTC time."""
    return datetime.combine(day, DAY_START, tzinfo=_tz(zone)).astimezone(ZoneInfo(UTC))


def closes_at(zone, day):
    """When this day's question closes: the start of the space day two days on."""
    return starts_at(zone, day + timedelta(days=OPEN_FOR_DAYS))


def is_open(zone, day, now):
    return starts_at(zone, day) <= _aware(now) < closes_at(zone, day)


def open_days(zone, now):
    """The days whose question can be answered now, newest first."""
    today = day_of(zone, now)
    return [today - timedelta(days=back) for back in range(OPEN_FOR_DAYS)]


def space_zone(couple):
    """The zone that sets this space's day: its own once set; until then the
    zone of the person who created it (the member in slot 1), else UTC."""
    if couple.day_zone:
        return couple.day_zone
    from couples.models import MEMBER_SLOTS, Membership

    creator = (Membership.objects.active().filter(couple=couple, slot=MEMBER_SLOTS[0])
               .values_list("user__time_zone", flat=True).first())
    return clean_zone(creator) or UTC


def person_zone(user, couple=None):
    """A person's own zone, for their notifications; until it's known, the
    space's, else UTC."""
    if clean_zone(user.time_zone):
        return clean_zone(user.time_zone)
    return space_zone(couple) if couple is not None else UTC
