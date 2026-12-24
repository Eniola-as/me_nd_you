import datetime
import logging

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from play.games.play_style import STYLES

from . import sources, steps
from .models import ActivityDay, Counter

logger = logging.getLogger(__name__)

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


def count_card(action, before):
    """A card the app wrote was put down: played, or skipped. Totals per
    card, to find the ones people avoid. Never someone's own question."""
    card = before.get("current")
    if not isinstance(card, dict) or card.get("custom") or not str(card.get("key", "")).isascii():
        return
    if action == "skip" or action in ("next", "choose", "draw"):
        bump(timezone.now().date(), f"card_{'skipped' if action == 'skip' else 'played'}:{card.get('key')}"[:60])


def count_round(room, action, before, after, user=None):
    """A committed game change: one round under its game and mode, if it
    played one."""
    count_card(action, before)
    if is_round(room.game, action, before, after):
        today = timezone.now().date()
        steps.note_round(user, room.variant)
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


def count_push(outcome):
    """A push that went out, found notifications turned off, or failed."""
    try:
        bump(timezone.now().date(), f"push:{outcome}")
    except Exception:  # Counting must never stop the next push.
        logger.exception("Couldn't count a push.")
