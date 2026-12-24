"""Share a Win and thank-you cards (docs/EXPANSION_PLAN.md §5.4; owner,
2026-12-01): small rituals, not games. One member shares good news or a
thank-you; the other sees it and can answer with something warm in one tap
or their own words. No counts, no streaks, no reminders, no pushes beyond
"your partner shared some good news".

How long: with "Save our answers" on for both when it's sent, it's kept
until either deletes it. Otherwise it goes SEEN_FOR after the other has seen
it, or UNSEEN_FOR after it was sent. Text is encrypted (chat.crypto), and
so is the picture it may carry (play.photos), which goes when it does."""

import base64
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from chat import crypto

from . import photos
from .models import NotePhoto, SpaceNote

MAX_LENGTH = 280
A_DAY = 5  # Notes per person per space per day.
SEEN_FOR = timedelta(days=7)
UNSEEN_FOR = timedelta(days=30)
SHOWN = 30  # On the page, newest first.

# Replies that are easy to mean: enthusiastic and curious (research calls it
# active constructive responding), never a bare thumbs-up.
QUICK_REPLIES = {
    SpaceNote.WIN: ["So proud of you!", "Tell me everything!", "We're celebrating this."],
    SpaceNote.THANKS: ["That means a lot. ❤️", "Always.", "You noticed!"],
}
STARTERS = ["Thank you for ", "I noticed when you ", "You made my week when you "]


class NoteError(Exception):
    pass


def _membership(user, couple):
    from couples.access import membership_in

    membership = membership_in(user, couple)
    if membership is None or membership.couple.closed_at is not None:
        raise NoteError("Open your space to do that.")
    return membership


def _clean(text):
    if not isinstance(text, str) or not text.strip():
        raise NoteError("Write something first.")
    if len(text.strip()) > MAX_LENGTH:
        raise NoteError(f"Keep it under {MAX_LENGTH} characters.")
    return text.strip()


def send(user, couple, kind, text, photo=None):
    """`photo`: an uploaded picture to go with it (play.photos), or None."""
    from couples.services import partner_in
    from notifications import services as notifications

    from .history import saving_on

    couple = _membership(user, couple).couple
    if kind not in dict(SpaceNote.KINDS):
        raise NoteError("Something went wrong. Please try again.")
    if partner_in(user, couple) is None:
        raise NoteError(f"You can send this once your {couple.other_word} has joined.")
    body = crypto.encrypt(_clean(text))
    try:
        picture = photos.prepare(photo)
    except photos.PhotoError as error:
        raise NoteError(str(error)) from None
    since = timezone.now() - timedelta(days=1)
    with transaction.atomic():
        if SpaceNote.objects.filter(couple=couple, author=user, created_at__gt=since).count() >= A_DAY:
            raise NoteError(f"That's {A_DAY} today. Save the next one for tomorrow.")
        if picture:
            try:
                photos.room_for(couple, picture)
            except photos.PhotoError as error:
                raise NoteError(str(error)) from None
        note = SpaceNote.objects.create(couple=couple, author=user, kind=kind, body=body, kept=saving_on(couple.pk))
        if picture:
            photos.attach(note, picture)
        notifications.notify_partner(user, couple.pk,
                                     notifications.WIN_SHARED if kind == SpaceNote.WIN else notifications.THANKED)
    return note


def reply(user, couple, note_id, text):
    """The other member's answer, once; a second one replaces it."""
    from notifications import services as notifications

    couple = _membership(user, couple).couple
    body = crypto.encrypt(_clean(text))
    with transaction.atomic():
        note = SpaceNote.objects.select_for_update().filter(couple=couple, pk=note_id).exclude(author=user).first()
        if note is None:
            raise NoteError("That one is gone.")
        note.reply, note.replied_at = body, timezone.now()
        note.seen_at = note.seen_at or note.replied_at
        note.save(update_fields=["reply", "replied_at", "seen_at"])
        notifications.notify_partner(user, couple.pk, notifications.NOTE_ANSWERED)


def delete(user, couple, note_id):
    """Either member removes a note, for both."""
    couple = _membership(user, couple).couple
    return bool(SpaceNote.objects.filter(couple=couple, pk=note_id).delete()[0])


def expire(now=None, couple=None):
    """Delete notes past their time. Returns how many."""
    now = now or timezone.now()
    due = SpaceNote.objects.filter(kept=False).filter(
        Q(seen_at__lte=now - SEEN_FOR) | Q(seen_at__isnull=True, created_at__lte=now - UNSEEN_FOR))
    if couple is not None:
        due = due.filter(couple=couple)
    return due.delete()[1].get("play.SpaceNote", 0)


def shown(user, couple, now=None):
    """This space's notes for this member's page, newest first; the other's
    count as seen from now."""
    now = now or timezone.now()
    couple = _membership(user, couple).couple
    expire(now, couple)
    SpaceNote.objects.filter(couple=couple, seen_at__isnull=True).exclude(author=user).update(seen_at=now)
    notes = list(SpaceNote.objects.filter(couple=couple).order_by("-created_at", "-pk")[:SHOWN])
    pictured = set(NotePhoto.objects.filter(note__in=[note.pk for note in notes]).values_list("note_id", flat=True))
    return [{
        "id": note.pk, "photo": note.pk in pictured, "kind": note.kind, "yours": note.author_id == user.pk, "sent_at": note.created_at,
        "text": crypto.decrypt(note.body) or "This one can't be shown.",
        "reply": (crypto.decrypt(note.reply) or "This one can't be shown.") if note.reply else "",
        "quick": QUICK_REPLIES[note.kind], "kept": note.kept,
        "goes_on": None if note.kept or note.seen_at is None else note.seen_at + SEEN_FOR,
    } for note in notes]


def export_for(user, couple):
    """Notes this member wrote, and their replies to the other's."""
    def picture(note):
        data = photos.read(couple, note.pk) if note.author_id == user.pk else None
        return {"your_photo_jpeg_base64": base64.b64encode(data).decode()} if data else {}

    return [{"kind": n.kind, **picture(n), "you_wrote": crypto.decrypt(n.body if n.author_id == user.pk else n.reply),
             "as": "note" if n.author_id == user.pk else "reply",
             "at": (n.created_at if n.author_id == user.pk else n.replied_at).isoformat()}
            for n in SpaceNote.objects.filter(couple=couple).order_by("created_at", "pk")
            if n.author_id == user.pk or n.reply]
