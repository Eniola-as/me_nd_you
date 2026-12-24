"""In-app notifications: created inside the change that caused them (so a
rolled-back change leaves none), at most one unread per kind, and shown only
to their member while they're in that couple space. A push goes out after
commit, only for a new notification (notifications.push)."""

from datetime import timedelta
from functools import partial

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Notification

CHAT = "chat_message"
ANSWERED = "partner_answered"
REVEALED = "answers_revealed"
TRUTH_ANSWERED = "truth_answered"  # A typed truth (Truth or Dare).
DONE_CLAIMED = "done_claimed"  # "I did it": a dare or challenge.
DONE_NOT_YET = "done_not_yet"
DONE_CONFIRMED = "done_confirmed"
# About the card on screen in a turn-based game; read once it moves on.
TURN_KINDS = (TRUTH_ANSWERED, DONE_CLAIMED, DONE_NOT_YET, DONE_CONFIRMED)
# A turn-based game waits for the other: Who Knows Who Best, Would You Rather.
YOUR_TURN = "your_turn"
# The other made the last move of a game played at their own pace.
GAME_OVER = "game_over"
# The person who was invited has joined the space.
JOINED = "partner_joined"
# Moments (play.notes): good news, a thank-you, an answer to either.
WIN_SHARED, THANKED, NOTE_ANSWERED = "win_shared", "thanked", "note_answered"
NOTE_KINDS = (WIN_SHARED, THANKED, NOTE_ANSWERED)
# One tap on the space page: no words, one at a time until it's seen.
THOUGHT = "thought_of_you"
MODE_REQUESTED = "mode_requested"
MODE_SWITCHED = "mode_switched"
# The other member changed the space's day (its time zone). In-app only,
# never pushed (owner, 2026-12-02).
DAY_ZONE_CHANGED = "day_zone_changed"
# The Daily Question (play.daily): the other answered; both answered. In-app
# only until its pushes (with their daily cap and quiet hours) are built.
DAILY_ANSWERED = "daily_answered"
DAILY_REVEALED = "daily_revealed"
DAILY_KINDS = (DAILY_ANSWERED, DAILY_REVEALED)
IN_APP_ONLY = (DAY_ZONE_CHANGED, *DAILY_KINDS)

RECENT = 20
# While one is unread, the same thing happening again sends a new alert only after this long.
ALERT_AGAIN = timedelta(hours=6)

# Push text: no names, modes or content, since it can show on a lock screen.
PUSH_TEXT = {
    CHAT: "Your partner sent you a message.",
    ANSWERED: "Your partner answered a question.",
    REVEALED: "Your answers are revealed.",
    TRUTH_ANSWERED: "Your partner answered their truth.",
    DONE_CLAIMED: "Your partner says they did it. Did they?",
    DONE_NOT_YET: "Your partner says not yet.",
    DONE_CONFIRMED: "Your partner confirmed it.",
    YOUR_TURN: "Your partner played. Your turn.",
    GAME_OVER: "Your game is finished. See how it went.",
    JOINED: "Your partner joined your space. Time to play.",
    WIN_SHARED: "Your partner shared some good news.",
    THANKED: "Your partner sent you a thank-you.",
    NOTE_ANSWERED: "Your partner answered your note.",
    THOUGHT: "Your partner is thinking of you.",
    MODE_REQUESTED: "Your partner wants to switch games.",
    MODE_SWITCHED: "Your game changed.",
}
# In a friends space the same, about "your friend" (owner, 2026-11-27): never names.
PUSH_TEXT_FRIENDS = {kind: text.replace("Your partner", "Your friend") for kind, text in PUSH_TEXT.items()}


def notify(recipient_id, couple_id, kind, mode=""):
    """Tell a member something happened. Returns True if this made a new
    unread notification (and so a push), False if one was already waiting."""
    with transaction.atomic():
        waiting = Notification.objects.filter(
            user_id=recipient_id, couple_id=couple_id, kind=kind, mode=mode, read_at__isnull=True
        ).first()
        if waiting:
            # Their phone may have been off or without data when the first
            # alert went out, so a later event sends another after a while.
            again = kind not in IN_APP_ONLY and not waiting.held and waiting.alerted_at < timezone.now() - ALERT_AGAIN
            if again:
                waiting.alerted_at = timezone.now()
            waiting.save(update_fields=["updated_at", "alerted_at"])  # Back to the top of the list.
            if again:
                _push(recipient_id, couple_id, kind, mode)
            return False
        try:
            with transaction.atomic():
                Notification.objects.create(user_id=recipient_id, couple_id=couple_id, kind=kind, mode=mode,
                                            alerted_at=timezone.now())
        except IntegrityError:
            return False  # Made by a simultaneous event; one is enough.
    if kind not in IN_APP_ONLY:
        _push(recipient_id, couple_id, kind, mode)
    return True


def _push(recipient_id, couple_id, kind, mode):
    from . import push

    # At night everything but a chat message waits for the morning (push.send_held).
    transaction.on_commit(partial(push.notify_user, recipient_id, couple_id, kind, url_for(kind, mode, couple_id)))


def day_zone_changed(actor, couple):
    """The actor changed this space's day: the other member gets one fresh
    notice. Earlier ones in this space go, for both: their text names the
    zone as it is now, so only the latest change can be described."""
    Notification.objects.filter(couple=couple, kind=DAY_ZONE_CHANGED).delete()
    notify_partner(actor, couple.pk, DAY_ZONE_CHANGED)


def notify_partner(actor, couple_id, kind, mode=""):
    """Notify the actor's partner in this couple, if there is one. True if
    it's a new notification (see notify)."""
    from couples.models import Membership

    partner_id = (Membership.objects.active().filter(couple_id=couple_id).exclude(user=actor)
                  .values_list("user_id", flat=True).first())
    return partner_id is not None and notify(partner_id, couple_id, kind, mode)


def current(user, couple=None):
    """This member's notifications in this space, or (couple=None) in all
    their active spaces; never in a space they've left."""
    from couples.models import Membership

    spaces = Membership.objects.active().filter(user=user).values_list("couple_id", flat=True)
    notes = Notification.objects.filter(user=user, couple_id__in=spaces)
    return notes if couple is None else notes.filter(couple_id=getattr(couple, "pk", couple))


def unread_count(user, couple=None):
    """Unread in this space, or (couple=None) in all the member's spaces."""
    return current(user, couple).filter(read_at__isnull=True).count()


def _space(couple):
    from couples.models import Couple

    return couple if isinstance(couple, Couple) else Couple.objects.get(pk=couple)


def recent(user, couple):
    """This member's latest notifications in this space, each with its text
    and link."""
    from couples.services import partner_in

    partner = partner_in(user, couple)
    name = partner.name_in(couple) if partner else f"Your {_space(couple).other_word}"
    return [dict(describe(note, name), id=note.pk, unread=note.read_at is None, at=note.updated_at)
            for note in current(user, couple)[:RECENT]]


def mark_read(user, kind=None, couple_id=None, mode=None, ids=None):
    """Mark this person's notifications read: of one kind, or of several at
    once (a list or tuple of kinds)."""
    notes = Notification.objects.filter(user=user, read_at__isnull=True)
    if isinstance(kind, (list, tuple)):
        notes = notes.filter(kind__in=kind)
    elif kind is not None:
        notes = notes.filter(kind=kind)
    if couple_id is not None:
        notes = notes.filter(couple_id=couple_id)
    if mode is not None:
        notes = notes.filter(mode=mode)
    if ids is not None:
        notes = notes.filter(pk__in=ids)
    return notes.update(read_at=timezone.now())


def mode_label(mode):
    from play.modes import LABELS

    return LABELS.get(mode, "a game")


def describe(note, partner_name):
    """The text and link for a notification. Built here, never stored, and
    never with anything anyone wrote."""
    label = mode_label(note.mode)
    texts = {
        CHAT: f"{partner_name} sent you a message",
        ANSWERED: f"{partner_name} answered a question in {label}",
        REVEALED: f"Your answers in {label} are revealed",
        TRUTH_ANSWERED: f"{partner_name} answered their truth in {label}",
        DONE_CLAIMED: f"{partner_name} says they did it in {label}",
        DONE_NOT_YET: f"{partner_name} says not yet in {label}",
        DONE_CONFIRMED: f"{partner_name} confirmed it in {label}",
        YOUR_TURN: f"{partner_name} played in {label}. Your turn.",
        GAME_OVER: f"{label} is finished. See how it went",
        JOINED: f"{partner_name} joined your space",
        WIN_SHARED: f"{partner_name} shared some good news",
        THANKED: f"{partner_name} sent you a thank-you",
        NOTE_ANSWERED: f"{partner_name} answered your note",
        THOUGHT: f"{partner_name} is thinking of you",
        MODE_REQUESTED: f"{partner_name} wants to switch to {label}",
        MODE_SWITCHED: f"Now playing {label}",
        DAILY_ANSWERED: f"{partner_name} answered the Daily Question. Your turn.",
        DAILY_REVEALED: "Your Daily Question answers are revealed",
    }
    if note.kind == DAY_ZONE_CHANGED:
        from play.days import space_zone, zone_label

        texts[DAY_ZONE_CHANGED] = (f"{partner_name} changed this space's day to start at 4am "
                                   f"{zone_label(space_zone(_space(note.couple_id)))} time")
    return {"text": texts.get(note.kind, "Something new in your space"),
            "url": url_for(note.kind, note.mode, note.couple_id)}


def url_for(kind, mode="", space_id=None):
    """Where a notification leads: a page of the space it's about; always a
    path on this site."""
    if space_id is None:
        return "/space/"
    space = f"/s/{space_id}/"
    if kind == CHAT:
        return f"{space}?chat=1"
    if kind in (MODE_REQUESTED, JOINED):
        return f"{space}modes/"
    if kind == DAY_ZONE_CHANGED:
        return f"{space}settings/#space-day"
    if kind in NOTE_KINDS:
        return f"{space}moments/"
    if kind in DAILY_KINDS:
        return f"{space}daily/"
    if kind in (ANSWERED, REVEALED, YOUR_TURN, GAME_OVER, *TURN_KINDS, MODE_SWITCHED) and mode:
        return f"{space}play/?mode={mode}"
    return space
