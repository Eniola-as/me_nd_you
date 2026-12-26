"""The figures on the Insights pages (docs/INSIGHTS_PLAN.md §2, §6a, §6b):
totals and rates only. History comes from the saved daily totals
(insights.jobs) and live counters; "right now" figures, the funnel and time
to pair from the live tables. Days are UTC. Daily figures cover the chosen
range (7 or 30 finished days, up to yesterday); weekly ones the last 12
weeks (Monday to Sunday, this week so far included)."""

import datetime
import statistics
from collections import defaultdict

from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.utils import timezone

from game.models import PLAY_MODES

from . import jobs, sources
from .counting import ROUND_ACTIONS
from .models import ActivityDay, Counter, Milestone

PLAY_MODE_LABELS = dict(PLAY_MODES)
SOURCE_LABELS = {"tiktok": "TikTok", "instagram": "Instagram", "whatsapp": "WhatsApp", "x": "X", "card": "A shared game", "other": "Other"}
STYLE_LABELS = {"team": "Team up", "race": "Race"}
RANGES = (7, 30)
DEFAULT_RANGE = 30
WEEKS = 12
PAIRED_WITHIN = datetime.timedelta(days=7)


def range_from(value):
    """?range=7 or ?range=30; anything else counts as 30."""
    return int(value) if value in {str(r) for r in RANGES} else DEFAULT_RANGE


def short(date):
    return f"{date.day} {date:%b}"


def _rate(part, whole, digits=0):
    if not whole:
        return None
    return round(100 * part / whole) if digits == 0 else round(part / whole, digits)


def _height(value, peak):
    """A bar's height in % of the chart; a zero stays empty."""
    return 0 if not value or not peak else max(2, round(100 * value / peak))


def _width(value, top):
    """A ranked row's bar, relative to the top row."""
    return 0 if not top else max(3, round(100 * value / top))


def _spark(values):
    peak = max(values, default=0) or 1
    last = max(len(values) - 1, 1)
    return " ".join(f"{round(100 * i / last)},{round(26 - 22 * v / peak)}" for i, v in enumerate(values))


def _ranked(rows, note=lambda row: ""):
    top = max((r["value"] for r in rows), default=0)
    return [{**r, "w": _width(r["value"], top), "note": note(r)} for r in rows]


def _day_bounds(first, last):
    start = datetime.datetime.combine(first, datetime.time(), tzinfo=datetime.timezone.utc)
    return start, datetime.datetime.combine(last + datetime.timedelta(days=1), datetime.time(),
                                            tzinfo=datetime.timezone.utc)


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


def _funnel(first, last, signed_out_views):
    """People new in the range (accounts still here), and how many of them
    are in a space that has had a second member, and of those, how many are
    in such a space where a round has been played (a card moving on, or a
    solved Emoji Decoder puzzle). Signed-out page views are page loads, not
    people: shown apart, never a step, no rate from them (owner, 4 Dec)."""
    from couples.models import Couple, Membership
    from play.models import RoomEvent, StyleRecord

    start, end = _day_bounds(first, last)
    new = set(get_user_model().objects.filter(date_joined__gte=start, date_joined__lt=end)
              .values_list("pk", flat=True))
    shared = Couple.objects.annotate(members=Count("memberships")).filter(members__gte=2)
    joined = set(Membership.objects.filter(user__in=new, couple__in=shared).values_list("user_id", flat=True))
    rounds = Q(pk__in=[])
    for game, action in ROUND_ACTIONS.items():
        rounds |= Q(room__game=game, kind=action)
    played_spaces = set(RoomEvent.objects.filter(rounds).values_list("room__couple_id", flat=True))
    played_spaces |= set(StyleRecord.objects.filter(solved__gt=0).values_list("space_id", flat=True))
    played = set(Membership.objects.filter(user__in=joined, couple__in=shared, couple_id__in=played_spaces)
                 .values_list("user_id", flat=True))
    steps = [("Signed up", len(new)), ("Joined a space with someone", len(joined)),
             ("Played a first game", len(played))]
    rows = []
    for i, (name, value) in enumerate(steps):
        previous = steps[i - 1][1] if i else 0
        note = f"· {_rate(value, previous)}% of previous" if i and previous else ""
        rows.append({"name": name, "value": value, "note": note})
    top = steps[0][1]
    return {"signed_out_views": signed_out_views,
            "steps": [{**r, "w": _width(r["value"], top)} for r in rows]}


def _pairing(first, last):
    """People who signed up 7 to 7 + range days ago (so each has had 7
    days): the share first in a space with someone within 7 days of signing
    up, and the median time it took those who have paired. From sign-up
    times and when each member joined a space (no new data)."""
    from couples.models import Membership

    start, end = _day_bounds(first - PAIRED_WITHIN, last - PAIRED_WITHIN)
    people = dict(get_user_model().objects.filter(date_joined__gte=start, date_joined__lt=end)
                  .values_list("pk", "date_joined"))
    spaces = defaultdict(list)
    for couple_id, user_id, joined_at in Membership.objects.filter(
            couple__memberships__user__in=people).values_list("couple_id", "user_id", "joined_at").distinct():
        spaces[couple_id].append((user_id, joined_at))
    paired_at = {}
    for members in spaces.values():
        for user_id, joined_at in members:
            others = [j for u, j in members if u != user_id]
            if user_id in people and others:
                moment = max(joined_at, min(others))
                paired_at[user_id] = min(moment, paired_at.get(user_id, moment))
    waits = [max(paired_at[pk] - people[pk], datetime.timedelta()) for pk in paired_at]
    within = sum(1 for wait in waits if wait <= PAIRED_WITHIN)
    median = None
    if waits:
        days = statistics.median(w.total_seconds() for w in waits) / 86400
        median = "under a day" if days < 1 else ("1 day" if round(days) == 1 else f"{round(days)} days")
    return {"people": len(people), "rate": _rate(within, len(people)), "median": median}


def build(days=DEFAULT_RANGE, now=None):
    now = now or timezone.now()
    today = now.astimezone(datetime.timezone.utc).date()
    span = [today - datetime.timedelta(days=n) for n in range(days, 0, -1)]
    this_monday = today - datetime.timedelta(days=today.weekday())
    mondays = [this_monday - datetime.timedelta(weeks=n) for n in range(WEEKS - 1, -1, -1)]
    first, last = span[0], span[-1]

    counters = defaultdict(int)
    for date, metric, value in Counter.objects.filter(date__gte=min(first, mondays[0]), date__lte=today) \
            .values_list("date", "metric", "value"):
        counters[(date, metric)] = value
    backfilled = {date for (date, metric) in counters if metric == jobs.BACKFILLED}

    def series(*metrics):
        points = [{"date": d, "label": short(d), "value": sum(counters[(d, m)] for m in metrics),
                   "backfilled": d in backfilled} for d in span]
        peak = max((p["value"] for p in points), default=0)
        for p in points:
            p["h"] = _height(p["value"], peak)
        return points

    def total(metric):
        return sum(counters[(d, metric)] for d in span)

    def chart(points):
        return {"points": points, "highest": max((p["value"] for p in points), default=0),
                "latest": points[-1]["value"] if points else 0, "spark": _spark([p["value"] for p in points])}

    page_views = series("page_views:signed_in", "page_views:signed_out")
    for point in page_views:
        point["signed_in"] = counters[(point["date"], "page_views:signed_in")]
        point["signed_out"] = counters[(point["date"], "page_views:signed_out")]
        point["h_in"] = round(100 * point["signed_in"] / point["value"]) if point["value"] else 0
        point["h_out"] = 100 - point["h_in"] if point["value"] else 0

    weeks = []
    for monday in mondays:
        week_days = [monday + datetime.timedelta(days=n) for n in range(7)]

        def week_sum(*metrics):
            return sum(counters[(d, m)] for d in week_days for m in metrics)

        weeks.append({
            "start": monday, "label": short(monday),
            "created_couple": week_sum("spaces_created:couple"),
            "created_friends": week_sum("spaces_created:friends"),
            "closed": week_sum("spaces_closed:couple", "spaces_closed:friends"),
            "invitations_created": week_sum("invitations_created"),
            "invitations_accepted": week_sum("invitations_accepted"),
        })
    invitation_peak = max([w["invitations_created"] for w in weeks] + [w["invitations_accepted"] for w in weeks])
    for w in weeks:
        w["made"] = w["created_couple"] + w["created_friends"]
    space_peak = max([w["made"] for w in weeks] + [w["closed"] for w in weeks])
    for w in weeks:
        w["h_sent"], w["h_accepted"] = (_height(w["invitations_created"], invitation_peak),
                                        _height(w["invitations_accepted"], invitation_peak))
        w["h_made"], w["h_closed"] = _height(w["made"], space_peak), _height(w["closed"], space_peak)

    by_mode, by_style, round_metrics = defaultdict(int), defaultdict(int), set()
    for (d, m), v in counters.items():
        if not first <= d <= last:
            continue
        if m.startswith("rounds:"):
            # Under the name players see; one mode's rooms add up.
            by_mode[PLAY_MODE_LABELS.get(m.split(":", 2)[2], m.split(":", 2)[2])] += v
            round_metrics.add(m)
        elif m.startswith("rounds_style:"):
            style = m.split(":", 2)[2]
            by_style[STYLE_LABELS.get(style, style)] += v
    rounds_by_mode = [{"mode": name, "rounds": n}
                      for name, n in sorted(by_mode.items(), key=lambda i: (-i[1], i[0]))]
    rounds = series(*sorted(round_metrics))

    opened, both, reactions = total("daily_opened"), total("daily_both_answered"), total("daily_reactions")
    source_rows = []
    for source in (*sources.SOURCES, sources.OTHER):
        visits, signups = total(f"visits_from:{source}"), total(f"signups_from:{source}")
        source_rows.append({"source": source, "visits": visits, "signups": signups,
                            "signup_rate": _rate(signups, visits)})

    def source_note(row):
        word = "sign-up" if row["signups"] == 1 else "sign-ups"
        rate = "" if row["signup_rate"] is None else f" · {row['signup_rate']}%"
        return f"· {row['signups']} {word}{rate}"

    sources_ranked = _ranked(
        sorted(({"name": SOURCE_LABELS[r["source"]], "value": r["visits"], "signups": r["signups"],
                 "signup_rate": r["signup_rate"]} for r in source_rows), key=lambda r: -r["value"]),
        source_note)

    users_new, active = series("users_new"), series("active_1d")
    installed = series("opens:home_screen")
    milestone = Milestone.objects.filter(key=Milestone.HOME_SCREEN_AND_STYLES).first()
    sent, accepted = total("invitations_created"), total("invitations_accepted")
    rate_7d = _rate(total("returned_7d"), total("cohort_7d"))
    top_source = max(source_rows, key=lambda r: r["visits"])
    most_played = rounds_by_mode[0] if rounds_by_mode else None
    signed_out_views = total("page_views:signed_out")

    active_people = ActivityDay.objects.filter(date__gte=first, date__lte=last).values("user").distinct().count()
    glance = [
        ("Active people", active_people, _spark([p["value"] for p in active])),
        ("New sign-ups", sum(p["value"] for p in users_new), _spark([p["value"] for p in users_new])),
        ("Page views", sum(p["value"] for p in page_views), _spark([p["value"] for p in page_views])),
        ("Rounds played", sum(p["value"] for p in rounds), _spark([p["value"] for p in rounds])),
    ]

    return {
        "days": days,
        "glance": glance,
        "range_label": f"last {days} days",
        "today": today,
        "first_day": first,
        "last_day": last,
        "now": _now_figures(today, counters),
        "users_new": users_new,
        "active": active,
        "page_views": page_views,
        "rounds": rounds,
        "charts": {"users_new": chart(users_new), "active": chart(active), "page_views": chart(page_views),
                   "rounds": chart(rounds), "installed": chart(installed)},
        "totals": {
            "active_people": active_people,
            "users_new": sum(p["value"] for p in users_new),
            "page_views": sum(p["value"] for p in page_views),
            "rounds": sum(p["value"] for p in rounds),
        },
        "highlights": {
            "top_source": (SOURCE_LABELS[top_source["source"]], top_source["visits"]) if top_source["visits"] else None,
            "most_played": (most_played["mode"], most_played["rounds"]) if most_played else None,
            "both_answered_rate": _rate(both, opened),
            "rate_7d": rate_7d,
        },
        "weeks": weeks,
        "acceptance_rate": _rate(sum(w["invitations_accepted"] for w in weeks),
                                 sum(w["invitations_created"] for w in weeks)),
        "invitations": {"sent": sent, "accepted": accepted, "rate": _rate(accepted, sent)},
        "rounds_by_mode": rounds_by_mode,
        "rounds_ranked": _ranked([{"name": r["mode"], "value": r["rounds"]} for r in rounds_by_mode],
                                 lambda r: "rounds"),
        "styles": _ranked(sorted(({"name": n, "value": v} for n, v in by_style.items()), key=lambda r: -r["value"]),
                          lambda r: "rounds"),
        "counted_from": milestone.date if milestone else None,
        "installed": {"total": sum(p["value"] for p in installed)},
        "daily": {
            "opened": opened, "both_answered": both,
            "both_answered_rate": _rate(both, opened),
            "reactions": reactions,
            "reactions_per_revealed_day": _rate(reactions, both, digits=1),
        },
        "returning": {
            "rate_7d": rate_7d,
            "rate_30d": _rate(total("returned_30d"), total("cohort_30d")),
        },
        "sources": source_rows,
        "sources_ranked": sources_ranked,
        "funnel": _funnel(first, last, signed_out_views),
        "pairing": _pairing(first, last),
        "backfilled_until": max((d for d in backfilled if d <= last), default=None),
    }
