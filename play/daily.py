"""The Daily Question (docs/DAILY_QUESTION_PLAN.md).

One question a day per space (the day is play.days). Each member answers
privately; the other's answer is shown only once both have answered, and
`view` is the one place that decides what a viewer sees, for the API, the
page and the export. Live updates and notifications only ever say that
something happened, never what anyone wrote.

How long answers stay (§4.1): a lone answer is deleted unseen when its
question closes; a revealed day stays 24 hours after the reveal or until
the question closes, whichever is later. The day's row stays, without any
text, for the days-connected count. `expire` does the deleting, on every
request to the space's Daily Question and (later) in the hourly job.

Content (§7): Sweet questions only; a friends space gets only questions
marked for friends; no repeats until the set runs out; depth 2 and 3 unlock
after enough days both answered (settings.DAILY_DEPTH_UNLOCK)."""

import datetime
import random
from datetime import timedelta
from functools import partial

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from chat import crypto
from chat.reaction_emoji import QUICK_REACTIONS, is_single_emoji
from couples.models import FRIENDS, Membership
from game.audience import for_space
from game.levels import SWEET
from game.models import DAILY, Question
from game.wording import LATER_DAILY, NOT_DAILY
from insights import counting as insight_counting

from . import days, taste
from .groups import mode_group_name
from .models import DailyAnswer, DailyDay, DailyReaction

MAX_ANSWER_LENGTH = 1000
REVEALED_FOR = timedelta(hours=24)
REACTIONS = QUICK_REACTIONS

_rng = random.Random()


class DailyError(Exception):
    status = 400
    message = "That didn't work."

    def __init__(self, message=None):
        super().__init__(message or self.message)


class NotMember(DailyError):
    status = 404
    message = "Not found."


class Invalid(DailyError):
    status = 400


class NotOpen(DailyError):
    status = 404
    message = "That question isn't open."


class Closed(DailyError):
    status = 409
    message = "This question has closed."


class AlreadyAnswered(DailyError):
    status = 409
    message = "You've already answered this one."


class NotRevealed(DailyError):
    status = 409
    message = "You can react once you've both answered."


# What a space may be given.

def _pool(couple):
    # Questions for any stage, plus the stage both members say they're at
    # (play.taste; owner, 2026-12-02: only any-stage ones until that's
    # known). Friends spaces never get anything for couples only, nor couple
    # spaces anything for friends only.
    return Question.objects.filter(mode=DAILY, level=SWEET, stage__in=taste.stages(couple),
                                   audience__in=for_space(couple.kind == FRIENDS))


def _allowed(couple, day):
    """Checked again whenever a day is shown or answered, not only when its
    question is picked."""
    # Not its stage: a day already open stays open when someone changes theirs.
    return day.question_id is not None and Question.objects.filter(
        pk=day.question_id, mode=DAILY, level=SWEET, audience__in=for_space(couple.kind == FRIENDS)).exists()


def unlocked_depth(couple):
    """1 to start; 2 after DAILY_DEPTH_UNLOCK[0] days both answered at depth 1;
    3 after DAILY_DEPTH_UNLOCK[1] more at depth 2."""
    both = DailyDay.objects.filter(couple=couple, both_answered_at__isnull=False)
    depth = 1
    for threshold in settings.DAILY_DEPTH_UNLOCK:
        if both.filter(question__depth=depth).count() < threshold:
            return depth
        depth += 1
    return depth


# How often each depth is asked, by the deepest one unlocked. Never two
# days of the deepest running: a heavy question is followed by a lighter one.
DEPTH_MIX = {1: {1: 1}, 2: {1: 45, 2: 55}, 3: {1: 45, 2: 40, 3: 15}}


def _pick(couple, avoid=()):
    """A question this space hasn't had, from the depths it has unlocked,
    likelier from topics either asked for and never from one either left
    out (play.taste). Once every allowed one has been used, the one used
    longest ago."""
    unlocked = unlocked_depth(couple)
    pool = _pool(couple).filter(depth__lte=unlocked).exclude(pk__in=avoid).exclude(text__in=NOT_DAILY)
    if unlocked == 1:  # Not in the first days.
        pool = pool.exclude(text__in=LATER_DAILY)
    liked = pool.exclude(category__in=taste.left_out(couple))
    pool = liked if liked.exists() else pool
    used = DailyDay.objects.filter(couple=couple, question__isnull=False)
    fresh = {depth: [] for depth in DEPTH_MIX[unlocked]}
    wanted = taste.wanted(couple)
    for pk, depth, category in (pool.exclude(pk__in=used.values("question_id")).order_by("pk")
                                .values_list("pk", "depth", "category")):
        fresh[depth].append((pk, taste.MORE_WEIGHT if category in wanted else 1))
    last_depth = used.order_by("-date").values_list("question__depth", flat=True).first()
    if unlocked == 3 and last_depth == 3 and any(fresh[depth] for depth in (1, 2)):
        fresh[3] = []
    depths = [depth for depth in fresh if fresh[depth]]
    if depths:
        depth = _rng.choices(depths, [DEPTH_MIX[unlocked][d] for d in depths])[0]
        keys, weights = zip(*fresh[depth])
        return _rng.choices(keys, weights)[0]
    last_used = (DailyDay.objects.filter(couple=couple, question__in=pool)
                 .values("question_id").annotate(last=Max("date")).order_by("last", "question_id").first())
    return last_used["question_id"] if last_used else None


def _members(couple):
    return list(Membership.objects.active().filter(couple=couple).select_related("user"))


def open_today(couple, now=None):
    """Today's day for this space, opened (its question picked) if it wasn't
    yet. None while there's no question to give or nobody to answer with."""
    now = now or timezone.now()
    date = days.day_of(days.space_zone(couple), now)
    existing = DailyDay.objects.filter(couple=couple, date=date).first()
    if existing is not None:
        return existing
    if len(_members(couple)) < 2:
        return None
    question_id = _pick(couple)
    if question_id is None:
        return None
    try:
        with transaction.atomic():
            return DailyDay.objects.create(couple=couple, date=date, question_id=question_id)
    except IntegrityError:  # Opened by the other member a moment ago.
        return DailyDay.objects.get(couple=couple, date=date)


# How long things stay.

def disappears_at(zone, day):
    """When a revealed day's answers are deleted."""
    return max(day.both_answered_at + REVEALED_FOR, days.closes_at(zone, day.date))


def expire(now=None, couple=None):
    """Delete what has run out: lone answers of closed questions, and
    revealed answers past their time (§4.1). Reactions go with them; the
    days stay. Returns how many answers were deleted."""
    now = now or timezone.now()
    # A day closes at 04:00 two days on, local time: in UTC, never before
    # 14:00 the day after its date (UTC+14). So only dates up to today in UTC.
    utc_today = now.astimezone(datetime.timezone.utc).date()
    candidates = DailyDay.objects.filter(answers__isnull=False, date__lte=utc_today).distinct()
    if couple is not None:
        candidates = candidates.filter(couple=couple)
    deleted = 0
    for day in candidates.select_related("couple"):
        zone = days.space_zone(day.couple)
        if day.both_answered_at is None:
            due = days.closes_at(zone, day.date) <= now
        else:
            due = disappears_at(zone, day) <= now
        if due:
            deleted += DailyAnswer.objects.filter(day=day).delete()[1].get("play.DailyAnswer", 0)
    return deleted


# What a viewer sees.

def _membership(user, couple):
    from couples.access import membership_in

    membership = membership_in(user, couple)
    if membership is None or membership.couple.closed_at is not None:
        raise NotMember()
    return membership


def _partner(user, couple, members=None):
    return next((m.user for m in (members or _members(couple)) if m.user_id != user.pk), None)


def _label(date, today):
    if date == today:
        return "Today"
    if date == today - timedelta(days=1):
        return "Yesterday"
    return f"{date.day} {date:%B}"


def _when(moment, zone):
    """"Friday at 4am" in the space's time zone."""
    local = moment.astimezone(days._tz(zone))
    hour = local.strftime("%I").lstrip("0") or "12"
    minutes = f":{local:%M}" if local.minute else ""
    return f"{local:%A} at {hour}{minutes}{local.strftime('%p').lower()}"


def _visible(zone, day, now):
    if days.is_open(zone, day.date, now):
        return True
    return day.both_answered_at is not None and now < disappears_at(zone, day)


def view(user, couple, day, now, zone=None, answers=None):
    """One day as this viewer may see it. The partner's answer and the
    reactions are included only once both have answered."""
    zone = zone or days.space_zone(couple)
    answers = answers if answers is not None else list(day.answers.prefetch_related("reactions"))
    mine = next((a for a in answers if a.author_id == user.pk), None)
    theirs = next((a for a in answers if a.author_id != user.pk), None)
    revealed = day.both_answered_at is not None and mine is not None and theirs is not None
    shown = {
        "date": day.date.isoformat(),
        "label": _label(day.date, days.day_of(zone, now)),
        "question": day.question.text,
        "open": days.is_open(zone, day.date, now),
        "closes_at": days.closes_at(zone, day.date).isoformat(),
        "my_answer": crypto.decrypt(mine.body) if mine else None,
        "partner_answered": theirs is not None,
        "revealed": revealed,
        "can_swap": can_swap(day, answers, days.day_of(zone, now)),
    }
    if revealed:
        mine_reactions = {r.user_id: r.emoji for r in mine.reactions.all()}
        theirs_reactions = {r.user_id: r.emoji for r in theirs.reactions.all()}
        gone = disappears_at(zone, day)
        shown.update({
            "partner_answer": crypto.decrypt(theirs.body),
            "my_reaction": theirs_reactions.get(user.pk),  # Mine, on their answer.
            "partner_reaction": mine_reactions.get(theirs.author_id),  # Theirs, on mine.
            "disappears_at": gone.isoformat(),
            "disappears_when": _when(gone, zone),
            "saved": _saved_record(day) is not None,  # In "Save our answers" (/answers/).
        })
    return shown


def page_for(user, couple, now=None):
    """Everything the Daily Question page and API show this member, newest
    day first."""
    now = now or timezone.now()
    _membership(user, couple)
    expire(now=now, couple=couple)
    open_today(couple, now=now)
    zone = days.space_zone(couple)
    members = _members(couple)
    partner = _partner(user, couple, members)
    shown = []
    for day in (DailyDay.objects.filter(couple=couple, date__gte=days.day_of(zone, now) - timedelta(days=3))
                .select_related("question").prefetch_related("answers__reactions").order_by("-date")):
        if _visible(zone, day, now) and _allowed(couple, day):
            shown.append(view(user, couple, day, now, zone, list(day.answers.all())))
    return {
        "days": shown,
        "zone": days.zone_label(zone),
        "partner": partner.name_in(couple) if partner else None,
        "waiting_for_partner": partner is None,
        "rhythm": rhythm(couple, now),
    }


# The kind streak (plan §6).

WEEK = 7


def glance(user, couple, now=None):
    """Today's question for the space page: {question, state}, where state is
    "yours" (still to answer), "waiting" or "both". None if there isn't one."""
    day = open_today(couple, now=now)
    if day is None or day.question is None or not _allowed(couple, day):
        return None
    answered = set(DailyAnswer.objects.filter(day=day).values_list("author_id", flat=True))
    state = "both" if day.both_answered_at else "waiting" if user.pk in answered else "yours"
    return {"question": day.question.text, "state": state, "partner_answered": bool(answered - {user.pk})}


def rhythm(couple, now=None):
    """Days connected (space days both answered: it only ever goes up) and
    the last 7 space days as dots. Never pushed, never worded as a loss."""
    now = now or timezone.now()
    today = days.day_of(days.space_zone(couple), now)
    both = DailyDay.objects.filter(couple=couple, both_answered_at__isnull=False)
    recent = set(both.filter(date__gt=today - timedelta(days=WEEK)).values_list("date", flat=True))
    week = [{"date": (today - timedelta(days=back)).isoformat(),
             "both": (today - timedelta(days=back)) in recent,
             "today": back == 0} for back in range(WEEK - 1, -1, -1)]
    return {"days_connected": both.count(), "week": week, "week_count": sum(d["both"] for d in week)}


# Answering and reacting.

def _day_for(couple, date, now, lock=False):
    zone = days.space_zone(couple)
    query = DailyDay.objects.filter(couple=couple, date=date).select_related("question")
    # of=("self",): PostgreSQL can't lock the nullable side of the question
    # join (SQLite ignores FOR UPDATE, so only the PostgreSQL gate sees this).
    day = (query.select_for_update(of=("self",)) if lock else query).first()
    if day is None or not _allowed(couple, day) or now < days.starts_at(zone, date):
        raise NotOpen()
    return day, zone


def _tell_pages(couple, event, date):
    """Each member's open pages of this space: only that something happened."""
    layer = get_channel_layer()
    if layer is None:
        return
    for member in Membership.objects.active().filter(couple=couple).values_list("user_id", flat=True):
        async_to_sync(layer.group_send)(mode_group_name(member, couple.pk),
                                        {"type": "daily.update", "event": event, "date": date.isoformat()})


def answer(user, couple, date, text, now=None):
    """Answer a day's question, once. The second answer reveals both."""
    from notifications import services as notifications

    now = now or timezone.now()
    if not isinstance(text, str) or not text.strip():
        raise Invalid("Write an answer first.")
    text = text.strip()
    if len(text) > MAX_ANSWER_LENGTH:
        raise Invalid(f"Keep it under {MAX_ANSWER_LENGTH} characters.")
    _membership(user, couple)
    body = crypto.encrypt(text)  # Before the transaction: a missing key changes nothing.
    with transaction.atomic():
        day, zone = _day_for(couple, date, now, lock=True)
        if now >= days.closes_at(zone, date):
            raise Closed()
        if DailyAnswer.objects.filter(day=day, author=user).exists():
            raise AlreadyAnswered()
        DailyAnswer.objects.create(day=day, author=user, body=body)
        revealed = DailyAnswer.objects.filter(day=day).count() >= 2
        if revealed:
            from .history import saving_on

            day.both_answered_at = now
            day.save(update_fields=["both_answered_at"])
            if saving_on(couple.pk):
                _save_day(day)
            notifications.mark_read(user, kind=notifications.DAILY_ANSWERED, couple_id=couple.pk)
            notifications.notify_partner(user, couple.pk, notifications.DAILY_REVEALED)
        else:
            notifications.notify_partner(user, couple.pk, notifications.DAILY_ANSWERED)
            partner = _partner(user, couple)
            if partner is not None:  # A push too, within their cap and quiet hours.
                from . import daily_push

                transaction.on_commit(partial(daily_push.your_turn, partner, day, now))
        transaction.on_commit(partial(_tell_pages, couple, "revealed" if revealed else "answered", date))
    return view(user, couple, day, now, zone)


def can_swap(day, answers, today):
    return day.date == today and not day.swapped and not answers


def swap(user, couple, date, now=None):
    """A different question for today, once a day, while nobody has
    answered. Either member may; nobody is told who."""
    now = now or timezone.now()
    _membership(user, couple)
    with transaction.atomic():
        day, zone = _day_for(couple, date, now, lock=True)
        if not can_swap(day, DailyAnswer.objects.filter(day=day).exists(), days.day_of(zone, now)):
            raise Invalid("Today's question can't be swapped now.")
        picked = _pick(couple, avoid=[day.question_id])
        if picked is None or picked == day.question_id:
            raise Invalid("There isn't another question to swap to.")
        day.question_id, day.swapped = picked, True
        day.save(update_fields=["question", "swapped"])
        transaction.on_commit(partial(_tell_pages, couple, "swapped", date))
    day.refresh_from_db()
    return view(user, couple, day, now, zone)


def react(user, couple, date, emoji, now=None):
    """Set this member's one reaction to the other's revealed answer. The
    same emoji again takes it back; another replaces it."""
    now = now or timezone.now()
    if not is_single_emoji(emoji):
        raise Invalid("Pick a single emoji.")
    _membership(user, couple)
    with transaction.atomic():
        day, zone = _day_for(couple, date, now, lock=True)
        answers = list(DailyAnswer.objects.filter(day=day))
        theirs = next((a for a in answers if a.author_id != user.pk), None)
        if not _visible(zone, day, now):
            raise NotOpen()
        if day.both_answered_at is None or theirs is None or len(answers) < 2:
            raise NotRevealed()
        existing = DailyReaction.objects.filter(answer=theirs, user=user).first()
        if existing is not None and existing.emoji == emoji:
            existing.delete()
        else:
            DailyReaction.objects.update_or_create(answer=theirs, user=user, defaults={"emoji": emoji})
            if existing is None:
                insight_counting.count_reaction(now)
        _sync_reactions(day)
        transaction.on_commit(partial(_tell_pages, couple, "reacted", date))
    return view(user, couple, day, now, zone)


# Saving through "Save our answers" (play.history; plan §4, §4.1).

def card_key(day):
    """A saved day's key among the saved answers ("q:12" is a Questions card)."""
    return f"d:{day.pk}"


def _saved_record(day):
    from .models import AnswerRecord

    return AnswerRecord.objects.filter(couple_id=day.couple_id, card=card_key(day)).first()


def _save_day(day):
    """Keep this revealed day in the space's saved answers, once. The
    answers are copied still encrypted; the question is encrypted too."""
    from .models import AnswerRecord, SavedAnswer

    record = _saved_record(day)
    if record is not None:
        return record
    answers = list(DailyAnswer.objects.filter(day=day))
    if day.both_answered_at is None or len(answers) < 2 or day.question is None:
        return None  # A lone answer is never saved.
    record = AnswerRecord.objects.create(couple_id=day.couple_id, card=card_key(day),
                                         question=crypto.encrypt(day.question.text), level=SWEET)
    SavedAnswer.objects.bulk_create(SavedAnswer(record=record, author_id=a.author_id, body=a.body) for a in answers)
    _sync_reactions(day, record)
    return record


def _sync_reactions(day, record=None):
    """Make a saved day's reactions match the live ones. A saved day that was
    deleted stays deleted."""
    from .models import SavedAnswer, SavedReaction

    record = record or _saved_record(day)
    if record is None:
        return
    saved = {a.author_id: a for a in SavedAnswer.objects.filter(record=record)}
    SavedReaction.objects.filter(answer__in=saved.values()).delete()
    SavedReaction.objects.bulk_create(
        SavedReaction(answer=saved[r.answer.author_id], user_id=r.user_id, emoji=r.emoji)
        for r in DailyReaction.objects.filter(answer__day=day).select_related("answer")
        if r.answer.author_id in saved
    )


def save_showing(couple, now=None):
    """Saving was just turned on (both now): keep the revealed days still
    showing, as Questions keeps the card on screen."""
    from .history import saving_on

    now = now or timezone.now()
    if not saving_on(couple.pk):
        return
    zone = days.space_zone(couple)
    for day in (DailyDay.objects.filter(couple=couple, both_answered_at__isnull=False, answers__isnull=False)
                .select_related("question").distinct()):
        if _visible(zone, day, now):
            try:
                _save_day(day)
            except crypto.ChatKeyMissing:
                return


# Download my data.

def days_for_export(couple):
    """The days connected and their dates; no questions, no answers."""
    dates = list(DailyDay.objects.filter(couple=couple, both_answered_at__isnull=False)
                 .order_by("date").values_list("date", flat=True))
    return {"days_connected": len(dates), "both_answered": [d.isoformat() for d in dates]}


def export_for(user, couple):
    """This member's own answers in this space, oldest first; the other's
    only for a revealed day."""
    entries = []
    mine = (DailyAnswer.objects.filter(day__couple=couple, author=user).select_related("day__question")
            .order_by("day__date"))
    for answer_row in mine:
        day = answer_row.day
        entry = {
            "date": day.date.isoformat(),
            "question": day.question.text if day.question else None,
            "your_answer": crypto.decrypt(answer_row.body),
            "answered_at": answer_row.answered_at.isoformat(),
        }
        if day.both_answered_at is not None:
            theirs = DailyAnswer.objects.filter(day=day).exclude(author=user).first()
            if theirs is not None:
                entry["partner_answer"] = crypto.decrypt(theirs.body)
        entries.append(entry)
    return entries
