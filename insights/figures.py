"""The figures on the Insights page (docs/INSIGHTS_PLAN.md §2, §6a): totals
and rates only. History comes from the saved daily totals (insights.jobs)
and live counters; "right now" figures from the live tables. Days are UTC.
Daily figures cover the 30 finished days up to yesterday; weekly ones the
last 12 weeks (Monday to Sunday, this week so far included)."""

import datetime
from collections import defaultdict

from django.contrib.auth import get_user_model
from django.utils import timezone

from . import jobs, sources
from .models import ActivityDay, Counter

DAYS = 30
WEEKS = 12


def _rate(part, whole, digits=0):
    if not whole:
        return None
    value = round(100 * part / whole) if digits == 0 else round(part / whole, digits)
    return value


def _now_figures(today, counters):
    from couples.models import COUPLE, FRIENDS, Couple
    from notifications.models import PushSubscription

    users = get_user_model().objects.filter(is_active=True)
    open_spaces = Couple.objects.filter(closed_at__isnull=True)

    def active_since(days):
        since = today - datetime.timedelta(days=days - 1)
        return ActivityDay.objects.filter(date__gte=since).values("user").distinct().count()

    return {
        "users": users.count(),
        "active_today": active_since(1),
        "active_7d": active_since(7),
        "active_30d": active_since(30),
        "page_views_today": counters[(today, "page_views:signed_in")] + counters[(today, "page_views:signed_out")],
        "open_couple_spaces": open_spaces.filter(kind=COUPLE).count(),
        "open_friends_spaces": open_spaces.filter(kind=FRIENDS).count(),
        "push_devices": PushSubscription.objects.count(),
        "daily_push_people": users.filter(daily_push=True, push_subscriptions__isnull=False).distinct().count(),
    }


def build(now=None):
    now = now or timezone.now()
    today = now.astimezone(datetime.timezone.utc).date()
    days = [today - datetime.timedelta(days=n) for n in range(DAYS, 0, -1)]
    this_monday = today - datetime.timedelta(days=today.weekday())
    mondays = [this_monday - datetime.timedelta(weeks=n) for n in range(WEEKS - 1, -1, -1)]
    first = min(days[0], mondays[0])

    counters = defaultdict(int)
    for date, metric, value in Counter.objects.filter(date__gte=first, date__lte=today).values_list(
            "date", "metric", "value"):
        counters[(date, metric)] = value
    backfilled = {date for (date, metric) in counters if metric == jobs.BACKFILLED}

    def series(*metrics):
        return [{"date": d, "value": sum(counters[(d, m)] for m in metrics), "backfilled": d in backfilled}
                for d in days]

    def total(prefix_or_metric):
        return sum(v for (d, m), v in counters.items()
                   if days[0] <= d <= days[-1] and m == prefix_or_metric)

    page_views = series("page_views:signed_in", "page_views:signed_out")
    for point in page_views:
        point["signed_in"] = counters[(point["date"], "page_views:signed_in")]
        point["signed_out"] = counters[(point["date"], "page_views:signed_out")]

    weeks = []
    for monday in mondays:
        week_days = [monday + datetime.timedelta(days=n) for n in range(7)]

        def week_sum(*metrics):
            return sum(counters[(d, m)] for d in week_days for m in metrics)

        weeks.append({
            "start": monday,
            "created_couple": week_sum("spaces_created:couple"),
            "created_friends": week_sum("spaces_created:friends"),
            "closed": week_sum("spaces_closed:couple", "spaces_closed:friends"),
            "invitations_created": week_sum("invitations_created"),
            "invitations_accepted": week_sum("invitations_accepted"),
        })

    rounds_by_mode = defaultdict(int)
    round_metrics = set()
    for (d, m), v in counters.items():
        if m.startswith("rounds:") and days[0] <= d <= days[-1]:
            _, game, mode = m.split(":", 2)
            rounds_by_mode[(game, mode)] += v
            round_metrics.add(m)

    opened, both, reactions = total("daily_opened"), total("daily_both_answered"), total("daily_reactions")
    source_rows = []
    for source in (*sources.SOURCES, sources.OTHER):
        visits, signups = total(f"visits_from:{source}"), total(f"signups_from:{source}")
        source_rows.append({"source": source, "visits": visits, "signups": signups,
                            "signup_rate": _rate(signups, visits)})

    return {
        "today": today,
        "first_day": days[0],
        "last_day": days[-1],
        "now": _now_figures(today, counters),
        "users_new": series("users_new"),
        "active": series("active_1d"),
        "page_views": page_views,
        "weeks": weeks,
        "acceptance_rate": _rate(sum(w["invitations_accepted"] for w in weeks),
                                 sum(w["invitations_created"] for w in weeks)),
        "rounds": series(*sorted(round_metrics)),
        "rounds_by_mode": [{"game": g, "mode": m, "rounds": n}
                           for (g, m), n in sorted(rounds_by_mode.items(), key=lambda i: (-i[1], i[0]))],
        "daily": {
            "opened": opened, "both_answered": both,
            "both_answered_rate": _rate(both, opened),
            "reactions": reactions,
            "reactions_per_revealed_day": _rate(reactions, both, digits=1),
        },
        "returning": {
            "rate_7d": _rate(total("returned_7d"), total("cohort_7d")),
            "rate_30d": _rate(total("returned_30d"), total("cohort_30d")),
        },
        "sources": source_rows,
        "backfilled_until": max(backfilled) if backfilled else None,
    }
