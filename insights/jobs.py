"""The nightly job (docs/INSIGHTS_PLAN.md §3, §4, §6a): for each finished
UTC day not yet done, save its totals as plain numbers; then delete
activity days older than 35 days and counters older than 2 years.

Runs from the daily purge trigger and, as a backup, the hourly purge on
app traffic (accounts.deletion). Safe to run again or at the same moment:
totals are set, never added, and a day is marked done only after them.

The first run also fills in past days from the data still kept, marked
BACKFILLED ("may undercount": purged accounts and spaces are gone, and
there are no activity days, page views or reactions from before)."""

import datetime

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Max, Min
from django.utils import timezone

from . import steps
from .counting import ROUND_ACTIONS
from .models import ActivityDay, Counter

DONE = "totals:done"
BACKFILLED = "totals:backfilled"
ACTIVITY_DAYS_KEPT = 35
COUNTERS_KEPT = 730  # Days: 2 years.
ONE_DAY = datetime.timedelta(days=1)


def _bounds(date):
    start = datetime.datetime.combine(date, datetime.time(), tzinfo=datetime.timezone.utc)
    return start, start + ONE_DAY


def _earliest_data_date(today):
    from couples.models import Couple, Invitation
    from play.models import DailyDay, RoomEvent

    candidates = [
        get_user_model().objects.aggregate(d=Min("date_joined"))["d"],
        Couple.objects.aggregate(d=Min("created_at"))["d"],
        Invitation.objects.aggregate(d=Min("created_at"))["d"],
        RoomEvent.objects.aggregate(d=Min("created_at"))["d"],
        DailyDay.objects.aggregate(d=Min("opened_at"))["d"],
    ]
    dates = [c.astimezone(datetime.timezone.utc).date() for c in candidates if c is not None]
    first_activity = ActivityDay.objects.aggregate(d=Min("date"))["d"]
    if first_activity is not None:
        dates.append(first_activity)
    return max(min(dates, default=today), today - datetime.timedelta(days=COUNTERS_KEPT))


def _event_totals(date, backfilled):
    from couples.models import Couple, Invitation
    from play.models import DailyDay, RoomEvent

    start, end = _bounds(date)
    totals = {
        "users_new": get_user_model().objects.filter(date_joined__gte=start, date_joined__lt=end).count(),
        "invitations_created": Invitation.objects.filter(created_at__gte=start, created_at__lt=end).count(),
        "invitations_accepted": Invitation.objects.filter(used_at__gte=start, used_at__lt=end).count(),
        "daily_opened": DailyDay.objects.filter(opened_at__gte=start, opened_at__lt=end).count(),
        "daily_both_answered": DailyDay.objects.filter(both_answered_at__gte=start, both_answered_at__lt=end).count(),
    }
    for field, name in (("created_at", "spaces_created"), ("closed_at", "spaces_closed")):
        rows = Couple.objects.filter(**{f"{field}__gte": start, f"{field}__lt": end}).values("kind")
        for row in rows.annotate(n=Count("pk")):
            totals[f"{name}:{row['kind']}"] = row["n"]
    if backfilled:
        # Rounds are counted as they happen (insights.counting); before
        # that, card games' rounds are read from the game history.
        events = RoomEvent.objects.filter(created_at__gte=start, created_at__lt=end)
        for game, action in ROUND_ACTIONS.items():
            rows = events.filter(room__game=game, kind=action).values("room__variant").annotate(n=Count("pk"))
            for row in rows:
                totals[f"rounds:{game}:{row['room__variant']}"] = row["n"]
    return totals


def _users_between(first, last):
    return set(ActivityDay.objects.filter(date__gte=first, date__lte=last).values_list("user_id", flat=True))


def _activity_totals(date):
    days = datetime.timedelta
    totals = {
        "active_1d": len(_users_between(date, date)),
        "active_7d": len(_users_between(date - days(6), date)),
        "active_30d": len(_users_between(date - days(29), date)),
    }
    for span in (7, 30):
        cohort = _users_between(date - days(span), date - days(span))
        totals[f"cohort_{span}d"] = len(cohort)
        totals[f"returned_{span}d"] = len(cohort & _users_between(date - days(span - 1), date))
    return totals


def _save_day(date, backfilled):
    totals = _event_totals(date, backfilled)
    if not backfilled:
        totals.update(_activity_totals(date))
    totals = {metric: n for metric, n in totals.items() if n}
    if backfilled:
        totals[BACKFILLED] = 1
    with transaction.atomic():
        for metric, n in totals.items():
            Counter.objects.update_or_create(date=date, metric=metric, defaults={"value": n})
        Counter.objects.update_or_create(date=date, metric=DONE, defaults={"value": 1})


def run_due(now=None):
    """Save every finished day's totals not saved yet, then delete what has
    run out. Returns how many days were saved."""
    now = now or timezone.now()
    today = now.astimezone(datetime.timezone.utc).date()
    last_done = Counter.objects.filter(metric=DONE).aggregate(d=Max("date"))["d"]
    if last_done is None:  # The first run: fill in the past.
        first = _earliest_data_date(today)
        first_activity = ActivityDay.objects.aggregate(d=Min("date"))["d"]
        live_from = min(today, first_activity) if first_activity else today
    else:
        first, live_from = last_done + ONE_DAY, None
    saved = 0
    date = first
    while date < today:
        _save_day(date, backfilled=live_from is not None and date < live_from)
        saved += 1
        date += ONE_DAY
    steps.forget(now)
    ActivityDay.objects.filter(date__lt=today - datetime.timedelta(days=ACTIVITY_DAYS_KEPT)).delete()
    Counter.objects.filter(date__lt=today - datetime.timedelta(days=COUNTERS_KEPT)).delete()
    return saved

