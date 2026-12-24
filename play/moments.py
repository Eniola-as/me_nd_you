"""Moments: one quiet page for what the two of them share (jury round 1,
2026-12-24): wins and thank-yous (play.notes), their dates with a countdown,
one saved answer from this time ago, and where the saved answers are.
Nothing on it is pushed, counted against anyone or sent anywhere."""

from datetime import timedelta

from django.utils import timezone

from chat import crypto

from . import days
from .models import AnswerRecord, SpaceDate

MAX_DATES, MAX_NAME = 8, 40
SUGGESTED = ["The day we met", "Next time we're together", "Anniversary", "Birthday"]
SUGGESTED_FRIENDS = ["The day we met", "Next time we hang out", "Birthday"]
# "A year ago", "a month ago": looked back to, newest first, within a few days.
LOOK_BACK = [(365, "About a year ago"), (182, "About six months ago"), (91, "About three months ago"),
             (30, "About a month ago")]
NEAR = timedelta(days=4)


class MomentError(Exception):
    pass


def _member(user, couple):
    from couples.access import membership_in

    membership = membership_in(user, couple)
    if membership is None or membership.couple.closed_at is not None:
        raise MomentError("Open your space to do that.")
    return membership.couple


def add_date(user, couple, name, date, yearly):
    import datetime

    couple = _member(user, couple)
    name = (name or "").strip()
    if not name or len(name) > MAX_NAME:
        raise MomentError(f"Give it a name of 1 to {MAX_NAME} characters.")
    try:
        date = datetime.date.fromisoformat(date or "")
    except ValueError:
        raise MomentError("Pick a day.") from None
    if not 1900 <= date.year <= 2100:
        raise MomentError("Pick a day.")
    if SpaceDate.objects.filter(couple=couple).count() >= MAX_DATES:
        raise MomentError(f"There's room for {MAX_DATES} dates. Remove one first.")
    return SpaceDate.objects.create(couple=couple, added_by=user, name=crypto.encrypt(name), date=date,
                                    yearly=bool(yearly))


def remove_date(user, couple, date_id):
    return bool(SpaceDate.objects.filter(couple=_member(user, couple), pk=date_id).delete()[0])


def _next(date, yearly, today):
    """The next time this day comes: itself, or its next anniversary (29
    February is kept on 28 February in other years)."""
    if not yearly or date >= today:
        return date
    for year in (today.year, today.year + 1):
        try:
            coming = date.replace(year=year)
        except ValueError:
            coming = date.replace(year=year, day=28)
        if coming >= today:
            return coming
    return date


def _plural(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def describe(date, yearly, today):
    """"In 12 days", "Today", "412 days ago"."""
    coming = _next(date, yearly, today)
    away = (coming - today).days
    if away == 0:
        years = today.year - date.year
        return f"Today. {_plural(years, 'year')}!" if yearly and years > 0 else "Today"
    if away == 1:
        return "Tomorrow"
    return f"In {_plural(away, 'day')}" if away > 0 else f"{_plural(-away, 'day')} ago"


def dates(couple, today):
    """Coming ones first, soonest first; then the ones gone by."""
    rows = []
    for row in SpaceDate.objects.filter(couple=couple):
        coming = _next(row.date, row.yearly, today)
        rows.append({"id": row.pk, "name": crypto.decrypt(row.name) or "A day of yours", "date": row.date,
                     "when": describe(row.date, row.yearly, today), "away": (coming - today).days,
                     # A day that comes back is worth both: how long it's been, too.
                     "since": f"{_plural((today - row.date).days, 'day')} so far"
                     if row.yearly and row.date < today else ""})
    return sorted(rows, key=lambda r: (r["away"] < 0, abs(r["away"]), r["id"]))


def look_back(user, couple, now):
    """One saved card from about a year, six, three or one months ago, that
    this member may see now; None if there isn't one."""
    from .history import records_for

    ids = None
    for back, label in LOOK_BACK:
        then = now - timedelta(days=back)
        ids = set(AnswerRecord.objects.filter(couple=couple, revealed_at__range=(then - NEAR, then + NEAR))
                  .values_list("pk", flat=True))
        if ids:
            card = next((c for c in records_for(user, couple)[0] if c["id"] in ids), None)
            if card:
                return dict(card, label=label)
    return None


def page_for(user, couple, now=None):
    from . import history, notes

    now = now or timezone.now()
    couple = _member(user, couple)
    today = now.astimezone(days._tz(days.space_zone(couple))).date()
    return {
        "notes": notes.shown(user, couple, now), "dates": dates(couple, today), "look_back": look_back(user, couple, now),
        "saving": history.saving_on(couple.pk), "room_for_dates": SpaceDate.objects.filter(couple=couple).count() < MAX_DATES,
        "suggested_dates": SUGGESTED_FRIENDS if couple.kind == "friends" else SUGGESTED,
        "starters": notes.STARTERS, "max_note": notes.MAX_LENGTH, "max_name": MAX_NAME,
    }


def export_for(couple):
    """The space's dates are both members' (either adds and removes them)."""
    return [{"name": crypto.decrypt(row.name), "date": row.date.isoformat(), "every_year": row.yearly}
            for row in SpaceDate.objects.filter(couple=couple)]
