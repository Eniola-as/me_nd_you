"""What the admin site shows (owner approved the drawing, 2026-12-24): what
needs the owner, whether new people reach a game, whether they come back, and
whether the app holds. Days are UTC, like insights.figures."""

import datetime
from collections import Counter as Tally
from collections import defaultdict

from django.conf import settings
from django.db import connection
from django.utils import timezone

from game.models import PLAY_MODES

from . import figures, speed, steps
from .models import ActivityDay, Counter, Problem, Release, Step, Trail

DAY = datetime.timedelta(days=1)
KINDS = {Step.BROKEN: ("✕", "Broken"), Step.LEFT: ("◐", "Left halfway"), Step.TAPS: ("◎", "Nothing happened"),
         Step.LOST: ("⚡", "Lost connection")}
BUSY = 60  # People at once this server holds, measured on a copy (Dec 2026).
WEEKS = 12
# Left halfway: worked out from totals and steps, since nothing marks it.
SIGN_UP = (Step.LEFT, "Sign up", "Opened the sign-up page and didn't finish")
LINK = (Step.LEFT, "Couple space", "Made a link that nobody opened in a day")
GAME = "Opened it and finished no round"
FEWEST = 3  # People, before "left halfway" is worth a line.


def _today():
    return timezone.now().astimezone(datetime.timezone.utc).date()


def _start(date):
    return datetime.datetime.combine(date, datetime.time(), tzinfo=datetime.timezone.utc)


def _totals(first, last):
    found = Tally()
    for metric, value in Counter.objects.filter(date__gte=first, date__lte=last).values_list("metric", "value"):
        found[metric] += value
    return found


def _change(now, before):
    if now == before:
        return {"up": None, "text": "the same as last week"}
    n = abs(now - before)
    return {"up": now > before, "text": f"{n} {'more' if now > before else 'fewer'} than last week"}


def _spark(values):
    low, high = min(values), max(values)
    last = max(len(values) - 1, 1)
    points = [(round(i * 96 / last + 2, 1), round(26 - 20 * (v - low) / ((high - low) or 1), 1)) for i, v in enumerate(values)]
    return {"points": " ".join(f"{x},{y}" for x, y in points), "x": points[-1][0], "y": points[-1][1]}


# Where people get stuck.

def _left_halfway(now):
    """{(kind, screen, what): people}: begun and not finished, last 7 days."""
    from couples.models import Invitation

    today = now.date()
    week = _totals(today - 6 * DAY, today)
    from django.contrib.auth import get_user_model

    joined = get_user_model().objects.filter(date_joined__gte=_start(today - 6 * DAY)).count()
    found = {}
    lost = week["door:register"] - joined
    if lost >= FEWEST:
        found[SIGN_UP] = lost
    waiting = Invitation.objects.filter(created_at__gte=now - 7 * DAY, created_at__lt=now - DAY, used_at=None).values(
        "created_by").distinct().count()
    if waiting:
        found[LINK] = waiting
    opened, finished = defaultdict(set), set()
    games = {label for _, label in PLAY_MODES}
    rows = Step.objects.filter(at__gte=now - 7 * DAY, kind__in=(Step.OPENED, Step.ROUND), screen__in=games)
    for trail, screen, kind in rows.values_list("trail_id", "screen", "kind").distinct():
        if kind == Step.ROUND:
            finished.add((trail, screen))
        else:
            opened[screen].add(trail)
    for screen, trails in opened.items():
        lost = sum((trail, screen) not in finished for trail in trails)
        if lost >= FEWEST:
            found[(Step.LEFT, screen, GAME)] = lost
    return found


def _how_many(key, n):
    """Sign-up is counted from page opens; the rest by person."""
    unit = "page open" if key == SIGN_UP else "person"
    return f"{n} {unit if n == 1 else {'person': 'people'}.get(unit, unit + 's')}"


def _phones(tally):
    return ", ".join(f"{name} {n}" for name, n in tally.most_common(3))


def problems(now=None):
    """Every problem still there in the last 30 days, worst first."""
    now = now or timezone.now()
    people, phones, tries, last = defaultdict(set), defaultdict(Tally), Tally(), {}
    rows = Step.objects.filter(kind__in=Step.STUCK, at__gte=now - steps.KEPT)
    for kind, screen, what, trail, phone, at in rows.values_list("kind", "screen", "what", "trail_id", "phone", "at"):
        key = (kind, screen, what)
        if trail not in people[key]:
            phones[key][phone] += 1
        people[key].add(trail)
        tries[key] += 1
        last[key] = max(at, last.get(key, at))
    left = _left_halfway(now)
    settled = set(Problem.objects.filter(state=Problem.FIXED, kind=Step.LEFT, fixed_at__gt=now - 7 * DAY)
                  .values_list("kind", "screen", "what"))
    for key in left:
        if key not in settled:  # Counted over 7 days, so a fix needs that long to show.
            steps.seen(*key, now)
    found = []
    order = {Problem.NEW: 0, Problem.LOOKING: 1, Problem.FIXED: 2, Problem.IGNORED: 3}
    for p in Problem.objects.all():
        key = (p.kind, p.screen, p.what)
        n = left.get(key, len(people[key]))
        if not n and p.state != Problem.FIXED:
            continue
        found.append({"id": p.pk, "kind": p.kind, "icon": KINDS[p.kind][0], "label": KINDS[p.kind][1], "screen": p.screen,
                      "what": p.what or KINDS[p.kind][1], "people": n, "how_many": _how_many(key, n), "tries": tries[key], "phones": _phones(phones[key]),
                      "since": p.since, "state": p.state, "state_label": p.get_state_display(),
                      "last": last.get(key), "fixed_at": p.fixed_at})
    # Broken before the rest, then by how many people it stops.
    found.sort(key=lambda p: (order[p["state"]], p["kind"] != Step.BROKEN, -p["people"]))
    return found


def stuck(kind=""):
    everything = problems()
    chips = [{"key": "", "label": "All", "n": len(everything), "current": kind not in KINDS}]
    chips += [{"key": key, "label": label, "n": sum(p["kind"] == key for p in everything), "current": kind == key}
              for key, (_, label) in KINDS.items()]
    return {"chips": chips, "problems": [p for p in everything if kind not in KINDS or p["kind"] == kind]}


def _lines(rows, start):
    lines = []
    for step in rows:
        gone = max(0, round((step.at - start).total_seconds()))
        clock = f"{gone // 60}:{gone % 60:02}"
        if lines and lines[-1]["words"] == _words(step):
            lines[-1]["times"] += 1
            continue
        lines.append({"words": _words(step), "clock": clock, "bad": step.kind in Step.STUCK, "times": 1, "at": step.at})
    return lines


def _words(step):
    if step.kind == Step.OPENED:
        return f"Opened {step.screen}"
    if step.kind == Step.ROUND:
        return f"Finished a round of {step.screen}"
    if step.kind == Step.DID:
        return f"{step.what} ({step.screen})"
    if step.kind == Step.TAPS:
        return f"Tapped {step.what} three times, and nothing happened"
    return step.what


def one_problem(p):
    now = timezone.now()
    found = Step.objects.filter(kind=p.kind, screen=p.screen, what=p.what, at__gte=now - steps.KEPT)
    latest = found.order_by("-at").first()
    lines = []
    if latest is not None:
        before = list(Step.objects.filter(trail=latest.trail_id, at__lte=latest.at, at__gte=latest.at - datetime.timedelta(minutes=15),
                                          pk__lte=latest.pk).order_by("-at", "-pk")[:12])[::-1]
        after = list(Step.objects.filter(trail=latest.trail_id, at__gte=latest.at, pk__gt=latest.pk,
                                         at__lte=latest.at + datetime.timedelta(minutes=5)).order_by("at", "pk")[:4])
        lines = _lines(before + after, before[0].at)
    seen, hits = set(), Tally()
    for trail, phone, home in found.values_list("trail_id", "phone", "home_screen"):
        if trail not in seen:
            seen.add(trail)
            hits[f"{phone}, {'home screen app' if home else 'browser'}"] += 1
    people = len(seen) or _left_halfway(now).get((p.kind, p.screen, p.what), 0)
    label, how_many = KINDS[p.kind][1], _how_many((p.kind, p.screen, p.what), people)
    copy = [f"Me & You, stuck: {p.what or label}", f"Where: {p.screen}. Kind: {label}.",
            f"{how_many}, {found.count()} times in 30 days, since {p.since:%d %b %H:%M} UTC."]
    if hits:
        copy.append("Phones: " + ", ".join(f"{name} {n}" for name, n in hits.most_common()))
    if lines:
        copy.append("Steps before it, the latest time:")
        copy += [f"  {line['clock']} {line['words']}{' x' + str(line['times']) if line['times'] > 1 else ''}" for line in lines]
    return {"id": p.pk, "title": p.what or label, "screen": p.screen, "kind": p.kind, "icon": KINDS[p.kind][0],
            "label": label, "how_many": how_many, "tries": found.count(), "since": p.since, "state": p.state,
            "state_label": p.get_state_display(), "lines": lines, "hits": hits.most_common(), "copy": "\n".join(copy)}


# People, by their codes.

FAR = ("Signed up", "Has a space", "Their person joined", "Opened a game", "Finished a round", "Came back another day",
       "Opened it from the home screen")


def people(now=None):
    from couples.models import Membership

    now = now or timezone.now()
    trails = {t.pk: t for t in Trail.objects.select_related("user").filter(user__is_active=True)}
    owners = {t.user_id: t.pk for t in trails.values()}
    spaces = defaultdict(set)
    for user, couple in Membership.objects.active().values_list("user_id", "couple_id"):
        spaces[couple].add(user)
    has_space, joined = set(), set()
    for members in spaces.values():
        has_space |= members
        if len(members) > 1:
            joined |= members
    games = {label for _, label in PLAY_MODES}
    seen = defaultdict(lambda: {"game": False, "round": False, "days": set(), "home": False, "last": None})
    for step in Step.objects.filter(trail__in=trails).iterator(chunk_size=500):
        s = seen[step.trail_id]
        s["game"] = s["game"] or step.screen in games
        s["round"] = s["round"] or step.kind == Step.ROUND
        s["home"] = s["home"] or step.home_screen
        s["days"].add(step.at.date())
        s["last"] = step
    rows = []
    for user, pk in owners.items():
        s, trail = seen[pk], trails[pk]
        far = [True, user in has_space, user in joined, s["game"], s["round"], len(s["days"]) > 1, s["home"]]
        last = s["last"]
        if last is not None and last.kind in Step.STUCK:
            state = "Stuck"
        elif last is None or now - last.at > 7 * DAY:
            state = "Quiet"
        elif user not in joined:
            state = "Waiting for their person"
        else:
            state = "Playing"
        rows.append({"code": trail.code, "state": state, "far": far, "n": sum(far),
                     "last": _words(last) if last else "Nothing yet", "at": last.at if last else trail.created_at})
    rows.sort(key=lambda r: (r["state"] != "Stuck", -r["at"].timestamp()))
    return rows[:100]


def person(trail):
    row = next((r for r in people() if r["code"] == trail.code), None)
    latest = list(trail.steps.order_by("-at", "-pk")[:200])
    days = defaultdict(list)
    for step in latest:
        days[timezone.localtime(step.at).date()].append(
            {"at": step.at, "words": _words(step), "bad": step.kind in Step.STUCK, "phone": step.phone})
    return {"code": trail.code, "row": row, "far": list(zip(FAR, row["far"])) if row else [], "days": sorted(days.items(), reverse=True)}


# Games.

def games():
    from game.models import Question

    today = _today()
    week = _totals(today - 6 * DAY, today)
    labels = dict(PLAY_MODES)
    rounds = Tally()
    for metric, n in week.items():
        if metric.startswith("rounds:"):
            mode = metric.split(":", 2)[2]
            rounds[labels.get(mode, mode)] += n
    opened, finished = defaultdict(set), defaultdict(set)
    rows = Step.objects.filter(at__gte=_start(today - 6 * DAY), kind__in=(Step.OPENED, Step.ROUND), screen__in=labels.values())
    for trail, screen, kind in rows.values_list("trail_id", "screen", "kind").distinct():
        (finished if kind == Step.ROUND else opened)[screen].add(trail)
    top = max(rounds.values(), default=0)
    found = []
    for name in labels.values():
        n, started = rounds[name], opened[name] | finished[name]
        if n or started:
            found.append({"name": name, "rounds": n, "w": round(100 * n / top) if top else 0,
                          "finished": round(100 * len(finished[name]) / len(started)) if started else None})
    found.sort(key=lambda g: -g["rounds"])
    month = _totals(today - 29 * DAY, today)
    skipped = []
    for metric, n in month.items():
        if metric.startswith("card_skipped:"):
            key = metric.split(":", 1)[1]
            shown = n + month[f"card_played:{key}"]
            if key.startswith("q:") and key[2:].isdigit() and shown >= 5 and n * 2 > shown:
                skipped.append({"key": key, "n": n, "shown": shown})
    skipped.sort(key=lambda c: -c["n"] / c["shown"])
    texts = dict(Question.objects.filter(pk__in=[c["key"][2:] for c in skipped]).values_list("pk", "text"))
    for c in skipped:
        c["pk"] = int(c["key"][2:])
        c["text"] = texts.get(c["pk"])
    return {"games": found, "skipped": [c for c in skipped if c["text"]][:10],
            "unplayed": [n for n in labels.values() if n not in {g["name"] for g in found}]}


# Whether the app holds.

def _database_mb():
    if connection.vendor != "postgresql":
        return None
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_database_size(current_database())")
        return cursor.fetchone()[0] / 1024 / 1024


def _keep_size(today, mb):
    """The database's size, once a day, to see how fast it grows."""
    Counter.objects.update_or_create(date=today, metric="database_kb", defaults={"value": round(mb * 1024)})


def _weeks_left(today, mb):
    earlier = Counter.objects.filter(metric="database_kb", date__gte=today - 30 * DAY, date__lte=today - 3 * DAY).order_by("date").first()
    if earlier is None:
        return None
    grown = mb - earlier.value / 1024
    if grown <= 0:
        return None
    return (settings.DATABASE_LIMIT_MB - mb) / (grown / (today - earlier.date).days * 7)


def _memory_mb():
    """The most this process has used; None where the system can't say (Windows)."""
    try:
        import resource
    except ImportError:
        return None
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def when(at):
    at = timezone.localtime(at)
    return f"{at.day} {at:%b %H:%M}"


def playing_now():
    from chat import presence

    return len({user for user, _ in list(presence._live)})


def health():
    today = _today()
    now_playing = playing_now()
    mb = _database_mb()
    meters = [{"title": "Here right now", "value": f"{now_playing} {'person' if now_playing == 1 else 'people'}",
               "pct": min(100, round(100 * now_playing / BUSY)), "watch": now_playing > BUSY * 0.7,
               "note": f"Comfortable up to about {BUSY}, by a test on a copy."}]
    if mb is not None:
        _keep_size(today, mb)
        weeks, pct = _weeks_left(today, mb), round(100 * mb / settings.DATABASE_LIMIT_MB)
        note = ("It isn't growing enough to fill up." if weeks is None or weeks > 100
                else f"At this pace it's full in about {max(1, round(weeks))} weeks.")
        meters.append({"title": "Database", "value": f"{mb:.0f} MB of {settings.DATABASE_LIMIT_MB} MB", "pct": min(100, pct),
                       "watch": pct >= 75, "note": note})
    day = _totals(today - DAY, today)
    half = speed.half_within({name.split(":")[1]: n for name, n in day.items() if name.startswith("page_ms:")})
    if half is not None:
        meters.append({"title": "Page speed", "value": f"{half / 1000:.1f} seconds", "pct": min(100, half // 20),
                       "watch": half > 1000, "note": "Half of pages are made faster than this, since yesterday."})
    sent, off, failed = day["push:sent"], day["push:off"], day["push:failed"]
    if sent + off + failed:
        meters.append({"title": "Alerts since yesterday", "value": f"{sent} of {sent + off + failed} went out",
                       "pct": round(100 * sent / (sent + off + failed)), "watch": failed > sent,
                       "note": f"{off} {'device has' if off == 1 else 'devices have'} turned them off, {failed} failed."})
    memory = _memory_mb()
    if memory is not None:
        meters.append({"title": "Memory", "value": f"{memory:.0f} MB of 512 MB", "pct": min(100, round(memory / 5.12)),
                       "watch": memory > 400, "note": "The most it has used since it last started."})
    release = Release.objects.order_by("-at").first()
    return {"meters": meters, "release": release,
            "new_since": [p for p in problems() if release and p["since"] >= release.at and p["state"] == Problem.NEW][:3]}


# Today.

def funnel():
    from couples.models import Invitation

    from django.contrib.auth import get_user_model

    today = _today()
    first, week = today - 6 * DAY, _totals(today - 6 * DAY, today)
    people_new = set(get_user_model().objects.filter(date_joined__gte=_start(first)).values_list("pk", flat=True))
    sent = set(Invitation.objects.filter(created_by__in=people_new).values_list("created_by", flat=True))
    base = {row["name"]: row["value"] for row in figures._funnel(first, today, 0)["steps"]}
    rows = [("Opened the front page", week["door:landing"]), ("Opened the sign-up page", week["door:register"]),
            ("Signed up", len(people_new)), ("Sent their link", len(sent)),
            ("Joined a space with someone", base["Joined a space with someone"]),
            ("Played a game together", base["Played a first game"])]
    top = max((n for _, n in rows), default=0)
    found = [{"name": name, "n": n, "w": round(100 * n / top) if top else 0, "lost": max(0, rows[i - 1][1] - n) if i else None}
             for i, (name, n) in enumerate(rows)]
    worst = max(found[1:], key=lambda r: r["lost"])
    if worst["lost"]:
        worst["worst"] = True
    return found


def today():
    from django.contrib.auth import get_user_model

    date = _today()
    monday = [date - datetime.timedelta(days=6 + 7 * n) for n in range(WEEKS)][::-1]  # Weeks ending today.
    joined = Tally((date - d.astimezone(datetime.timezone.utc).date()).days // 7 for d in
                   get_user_model().objects.filter(date_joined__gte=_start(monday[0])).values_list("date_joined", flat=True))
    new = [joined[WEEKS - 1 - i] for i in range(WEEKS)]
    active, rounds, back = [], [], []
    counters = defaultdict(Tally)
    for d, metric, value in Counter.objects.filter(date__gte=monday[0]).values_list("date", "metric", "value"):
        counters[WEEKS - 1 - (date - d).days // 7][metric] += value
    for i, start in enumerate(monday):
        c = counters[i]
        rounds.append(sum(n for metric, n in c.items() if metric.startswith("rounds:")))
        back.append(round(100 * c["returned_7d"] / c["cohort_7d"]) if c["cohort_7d"] else 0)
    recent = ActivityDay.objects.filter(date__gt=date - 7 * DAY).values("user").distinct().count()
    before = ActivityDay.objects.filter(date__gt=date - 14 * DAY, date__lte=date - 7 * DAY).values("user").distinct().count()
    active = [before, recent]
    tiles = [
        {"title": "New people this week", "value": new[-1], "change": _change(new[-1], new[-2]), "spark": _spark(new)},
        {"title": "People here this week", "value": recent, "change": _change(recent, before), "spark": _spark(active)},
        {"title": "Came back in 7 days", "value": f"{back[-1]}%", "change": _change(back[-1], back[-2]), "spark": _spark(back)},
        {"title": "Rounds played this week", "value": rounds[-1], "change": _change(rounds[-1], rounds[-2]), "spark": _spark(rounds)},
    ]
    needs = [{"kind": p["kind"], "icon": p["icon"], "title": f"{p['screen']}: {p['what'][0].lower()}{p['what'][1:]}",
              "note": f"{p['how_many']}, since {when(p['since'])}",
              "href": f"/insights/stuck/{p['id']}/", "go": "See the steps"}
             for p in problems() if p["state"] == Problem.NEW][:4]
    needs += [{"kind": "watch", "icon": "▲", "title": f"{m['title']}: {m['value']}", "note": m["note"],
               "href": "/insights/health/", "go": "See health"} for m in health()["meters"] if m["watch"]]
    return {"tiles": tiles, "needs": needs, "funnel": funnel(), "here": playing_now()}
