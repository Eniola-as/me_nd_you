"""Re-encrypt every chat message, every saved answer (play.history) and
every Daily Question answer with the first key in CHAT_ENCRYPTION_KEYS.

Rotating a key: put the new key first ("new,old"), deploy, run this
command, then remove the old key. Anything no key can decrypt is counted
and left as it is."""

from cryptography.fernet import InvalidToken
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from chat import crypto
from chat.models import ChatMessage
from play.models import AnswerRecord, DailyAnswer, NotePhoto, SavedAnswer, SpaceDate, SpaceNote


def _rotate_all(model, field, rotate=crypto.rotate, only=None):
    """(re-encrypted, unreadable) for one encrypted field of every row."""
    done = unreadable = 0
    for row_id in model.objects.filter(**(only or {})).values_list("pk", flat=True).iterator():
        with transaction.atomic():
            row = model.objects.select_for_update().filter(pk=row_id).first()
            if row is None:
                continue  # Deleted meanwhile.
            if not getattr(row, field):
                continue  # Nothing there yet (a note without a reply).
            try:
                setattr(row, field, rotate(getattr(row, field)))
            except (InvalidToken, ValueError):
                unreadable += 1
                continue
            row.save(update_fields=[field])
            done += 1
    return done, unreadable


class Command(BaseCommand):
    help = "Re-encrypt every chat message and saved answer with the first key in CHAT_ENCRYPTION_KEYS."

    def handle(self, *args, **options):
        if not settings.CHAT_ENCRYPTION_KEYS:
            raise CommandError("CHAT_ENCRYPTION_KEYS is not set; nothing can be re-encrypted.")
        done, unreadable = _rotate_all(ChatMessage, "body", only={"chat_key": None})  # Not the ones only phones can open.
        summary = f"Re-encrypted {done} messages"
        if unreadable:
            summary += f"; {unreadable} could not be decrypted and were left as they are"
        self.stdout.write(summary + ".")
        cards, cards_unreadable = _rotate_all(AnswerRecord, "question")
        answers, answers_unreadable = _rotate_all(SavedAnswer, "body")
        summary = f"Saved answers: re-encrypted {cards} cards and {answers} answers"
        if cards_unreadable + answers_unreadable:
            summary += f"; {cards_unreadable + answers_unreadable} could not be decrypted and were left as they are"
        self.stdout.write(summary + ".")
        daily, daily_unreadable = _rotate_all(DailyAnswer, "body")
        summary = f"Daily Question: re-encrypted {daily} answers"
        if daily_unreadable:
            summary += f"; {daily_unreadable} could not be decrypted and were left as they are"
        self.stdout.write(summary + ".")
        moments = [_rotate_all(SpaceNote, "body"), _rotate_all(SpaceNote, "reply"), _rotate_all(SpaceDate, "name")]
        moments.append(_rotate_all(NotePhoto, "data", crypto.rotate_bytes))
        summary = f"Moments: re-encrypted {sum(done for done, _ in moments)} notes, replies, photos and dates"
        if sum(bad for _, bad in moments):
            summary += f"; {sum(bad for _, bad in moments)} could not be decrypted and were left as they are"
        self.stdout.write(summary + ".")
