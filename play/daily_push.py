"""Daily Question pushes (docs/DAILY_QUESTION_PLAN.md §5, §5.1; owner,
2026-12-01/02).

- At most CAP Daily Question pushes per person per day, across all their
  spaces, counted on the person's own date. Over the cap: in-app only.
- "Your turn": at once when the partner answers, if it's 08:00-22:00 for
  the recipient; otherwise held (DailyHeldTurn) and sent from 08:00 by the
  hourly job, or dropped if they've answered or the question has gone.
- "Today's question is ready": at each person's chosen hour (default
  19:00), by the hourly job, one push for all their spaces with today's
  question still to answer. More than READY_LATE late: skipped. Once a day.
- A person's zone is their own, else the space's (play.days.person_zone).
- Push texts never hold names, questions or answers. Other pushes are not
  part of the cap. At night all but chat messages wait too, and go out as
  one in the morning (notifications.push.send_held).

run_hourly is the job; /internal/daily/ calls it (GitHub, hourly at :23)."""

import logging
import threading
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connections, transaction
from django.utils import timezone

from couples.models import FRIENDS, Membership

from . import days
from .models import DailyAnswer, DailyDay, DailyHeldTurn, DailyPush

logger = logging.getLogger(__name__)

CAP = 2
QUIET_FROM, QUIET_UNTIL = 22, 8  # Local hours: 22:00 to 08:00.
READY_LATE = timedelta(hours=3)
HOURS = range(8, 22)  # The reminder hours a person may choose.
KEEP_RECORDS = timedelta(days=7)
TRIGGER_MINUTE = 23  # The GitHub schedule's minute past each hour.

# The backup trigger (owner, 2026-12-02, option A): the first request after
# each RUN_INTERVAL starts the job in the background. One run at a time in
# this process, whoever started it (traffic or the GitHub trigger).
LAST_RUN_KEY = "daily:last-run"
RUN_INTERVAL = 60 * 60  # Seconds; counted per process, like the account purge.
_running = threading.Lock()

YOUR_TURN_TEXT = {"couple": "Your partner answered the Daily Question. Your turn.",
                  "friends": "Your friend answered the Daily Question. Your turn."}


def _local(user, couple, now):
    return now.astimezone(days._tz(days.person_zone(user, couple)))


def quiet(local):
    return local.hour >= QUIET_FROM or local.hour < QUIET_UNTIL


def _send(user, kind, local, body, url, tag):
    """Push it unless the person's cap is reached. True if it went out."""
    from notifications import push

    with transaction.atomic():
        # One at a time per person, so two can't both slip under the cap.
        get_user_model().objects.select_for_update().filter(pk=user.pk).first()
        if DailyPush.objects.filter(user=user, local_date=local.date()).count() >= CAP:
            return False
        if kind == DailyPush.READY and DailyPush.objects.filter(user=user, local_date=local.date(),
                                                                kind=DailyPush.READY).exists():
            return False
        if not push.send_text(user.pk, body, url, tag):
            return False  # No device to send to: the cap isn't used.
        DailyPush.objects.create(user=user, kind=kind, local_date=local.date())
        return True


def _send_turn(user, day, local):
    couple = day.couple
    return _send(user, DailyPush.YOUR_TURN, local,
                 YOUR_TURN_TEXT["friends" if couple.kind == FRIENDS else "couple"],
                 f"/s/{couple.pk}/daily/", f"daily-turn-{couple.pk}")


def your_turn(recipient, day, now=None):
    """The partner just answered `day` and the recipient hasn't: tell them,
    now or at 08:00."""
    from chat import presence

    now = now or timezone.now()
    recipient = get_user_model().objects.get(pk=recipient.pk)  # Their settings as they are now.
    if not recipient.daily_push:
        return
    if presence.status(recipient.pk, day.couple_id)["online"]:
        return  # In the space: they see it there.
    local = _local(recipient, day.couple, now)
    if quiet(local):
        DailyHeldTurn.objects.get_or_create(user=recipient, day=day)
        return
    _send_turn(recipient, day, local)


def _still_their_turn(user, day, now):
    zone = days.space_zone(day.couple)
    return (day.both_answered_at is None and days.is_open(zone, day.date, now)
            and not DailyAnswer.objects.filter(day=day, author=user).exists()
            and DailyAnswer.objects.filter(day=day).exclude(author=user).exists())


def _held(now):
    sent = dropped = 0
    for held in DailyHeldTurn.objects.select_related("user", "day__couple"):
        user, day = held.user, held.day
        local = _local(user, day.couple, now)
        if quiet(local) and _still_their_turn(user, day, now) and user.daily_push:
            continue  # Still night: keep it.
        # Claim it: only the run that deletes the row sends it, so two runs
        # in the same hour (traffic and GitHub) can't both.
        if DailyHeldTurn.objects.filter(pk=held.pk).delete()[0] == 0:
            continue
        if user.daily_push and _still_their_turn(user, day, now) and _send_turn(user, day, local):
            sent += 1
        else:
            dropped += 1
    return sent, dropped


def _ready(now):
    from . import daily

    sent = skipped_late = 0
    members = (Membership.objects.active().filter(couple__closed_at__isnull=True, user__daily_push=True)
               .select_related("user", "couple").order_by("user_id", "joined_at"))
    by_user = {}
    for membership in members:
        by_user.setdefault(membership.user_id, []).append(membership)
    for memberships in by_user.values():
        user = memberships[0].user
        local = _local(user, memberships[0].couple, now)
        due = local.replace(hour=user.daily_push_hour, minute=0, second=0, microsecond=0)
        if local < due:
            continue  # Not yet.
        late = local >= due + READY_LATE
        skip_key = f"daily:skipped-late:{user.pk}:{local.date().isoformat()}"
        if late and cache.get(skip_key):
            continue  # Already counted today.
        if DailyPush.objects.filter(user=user, local_date=local.date(), kind=DailyPush.READY).exists():
            continue
        waiting = []
        for membership in memberships:
            day = daily.open_today(membership.couple, now=now)
            if day is not None and not DailyAnswer.objects.filter(day=day, author=user).exists():
                waiting.append(membership.couple)
        if not waiting:
            continue
        if late:  # Too late for a reminder today: skipped, and counted once (aggregate only).
            cache.set(skip_key, True, 2 * 24 * 60 * 60)
            skipped_late += 1
            continue
        if len(waiting) == 1:
            body, url = "Today's question is ready.", f"/s/{waiting[0].pk}/daily/"
        else:
            body, url = f"Today's questions are ready in {len(waiting)} spaces.", "/spaces/"
        if _send(user, DailyPush.READY, local, body, url, "daily-ready"):
            sent += 1
    return sent, skipped_late


def run_hourly(now=None):
    """The hourly job. Safe to run late, twice or out of order: nothing is
    sent twice. Returns counts only."""
    from notifications import push

    from . import daily, notes, services

    now = now or timezone.now()
    deleted = daily.expire(now=now)
    notes.expire(now=now)
    services.expire_own_pace(now=now)
    turns, dropped = _held(now)
    ready, skipped_late = _ready(now)
    push.send_held(now=now)
    DailyPush.objects.filter(local_date__lt=(now - KEEP_RECORDS).date()).delete()  # Kept a week.
    return {"ready": ready, "ready_skipped_late": skipped_late, "your_turn": turns, "dropped": dropped,
            "deleted_answers": deleted}


def start_thread(fn):
    """Run off the request thread (tests replace this)."""
    threading.Thread(target=fn, daemon=True).start()


def _run_and_release():
    try:
        result = run_hourly()
        logger.info("Daily job ran from app traffic: %s", result)
    except Exception:
        logger.exception("The Daily job failed; it will run again after the interval or from the trigger.")
    finally:
        _running.release()
        connections.close_all()  # This thread's own database connection.


def maybe_run_in_background():
    """Start the job from app traffic, at most once per RUN_INTERVAL and
    never while a run is going. Never slows or breaks the request. True if
    it started."""
    from django.conf import settings

    if not settings.DAILY_JOB_ON_TRAFFIC:
        return False
    if not cache.add(LAST_RUN_KEY, True, RUN_INTERVAL):
        return False
    if not _running.acquire(blocking=False):
        return False
    try:
        start_thread(_run_and_release)
    except Exception:
        _running.release()
        logger.exception("Couldn't start the Daily job.")
        return False
    return True


def run_now(now=None):
    """For the GitHub trigger: run in this request, unless a run is going."""
    if not _running.acquire(blocking=False):
        return None
    try:
        return run_hourly(now=now)
    finally:
        _running.release()


def late_minutes(now):
    """How long after its :23 slot this run started (for measuring GitHub's
    schedule, plan §5.1)."""
    slot = now.replace(minute=TRIGGER_MINUTE, second=0, microsecond=0)
    if now < slot:
        slot -= timedelta(hours=1)
    return int((now - slot).total_seconds() // 60)
