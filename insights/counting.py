import datetime

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from play.games.play_style import STYLES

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


# A round of a card game: the card moving on, by each game's own action.
# Puzzle games (Emoji Decoder) count a round when it ends.
ROUND_ACTIONS = {
    "questions": "next", "answer_reveal": "next", "pick_reveal": "next", "truth_or_dare": "choose",
    "challenge_turns": "draw", "mixed_turns": "next",
}


def is_round(game, action, before, after):
    if game in ROUND_ACTIONS:
        return action == ROUND_ACTIONS[game]
    return before.get("phase") != "round_over" and after.get("phase") == "round_over"


def count_round(room, action, before, after):
    """A committed game change: one round under its game and mode, if it
    played one."""
    if is_round(room.game, action, before, after):
        today = timezone.now().date()
        bump(today, f"rounds:{room.game}:{room.variant}")
        # Emoji Decoder's style, Race or Team up (counted from insights 0002).
        if after.get("style") in STYLES:
            bump(today, f"rounds_style:{room.game}:{after['style']}")


def count_reaction(now):
    """A new Daily Question reaction, on its UTC day. Nobody is stored."""
    bump(now.astimezone(datetime.timezone.utc).date(), "daily_reactions")


def count_signup(value):
    """A sign-up that carried a source from a ?ref= visit."""
    if value is not None:
        bump(timezone.now().date(), f"signups_from:{sources.normalize(value)}")
