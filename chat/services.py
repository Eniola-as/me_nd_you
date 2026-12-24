"""Chat rules. Every call re-checks that the user is an active member of
the couple, inside the transaction, and partners are told about changes
only after they commit. Message text is encrypted at rest (chat.crypto)."""

import datetime
import uuid
from functools import partial

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.utils import timezone

from accounts.consents import with_consents
from couples.models import Membership
from notifications import services as notifications

from . import crypto, keys, presence
from .groups import chat_group_name, chat_reader_group_name
from .models import ChatMessage, ChatReaction
from .reaction_emoji import is_single_emoji

MAX_LENGTH = 1000
PAGE_SIZE = 50
RATE_LIMIT = 30  # Messages per person per RATE_WINDOW.
RATE_WINDOW = datetime.timedelta(minutes=1)


class ChatError(Exception):
    pass


class Forbidden(ChatError):
    """Not an active member of this couple (any more)."""


class Invalid(ChatError):
    pass


class RateLimited(ChatError):
    pass


class KeysChanged(ChatError):
    """The phone has to look at the chat's keys again first (chat.keys)."""


def membership(user, couple_id, lock=False):
    """The user's active membership of this couple, or Forbidden."""
    if not getattr(user, "is_authenticated", False):
        raise Forbidden()
    memberships = with_consents(Membership.objects.active()).filter(user=user, couple_id=couple_id)
    if lock:
        memberships = memberships.select_for_update()
    found = memberships.first()
    # Missing a required consent (or not yet accepting a new policy
    # version) counts as no access, on connect and on every message.
    if found is None or not found.all_consents:
        raise Forbidden()
    return found


def send(user, couple_id, text, request_id, reply_to=None, key=None, data=None):
    """Save a message, optionally a reply to an earlier one in this chat
    (`reply_to`, its id; only the id is stored). `key` and `data` instead of
    `text`: the sender's phone locked it (chat.keys)."""
    request_id = _uuid_or_none(request_id)
    locked = key is not None or data is not None
    if locked and request_id is None:
        raise Invalid("Bad request id.")
    if not locked and (not isinstance(text, str) or not text.strip() or len(text.strip()) > MAX_LENGTH):
        raise Invalid(f"Messages need 1 to {MAX_LENGTH} characters.")
    if reply_to is not None and (type(reply_to) is not int or reply_to < 1):
        raise Invalid("That message isn't in this chat.")
    with transaction.atomic():
        # Locking the membership row serialises one person's sends, so the
        # rate limit can't be raced.
        membership(user, couple_id, lock=True)
        if request_id:
            existing = ChatMessage.objects.filter(author=user, request_id=request_id, couple_id=couple_id).first()
            if existing:
                return existing  # A retry of a send that was already saved.
        since = timezone.now() - RATE_WINDOW
        if ChatMessage.objects.filter(author=user, created_at__gt=since).count() >= RATE_LIMIT:
            raise RateLimited(f"That's {RATE_LIMIT} messages in a minute. Wait a moment.")
        # Only a message in this chat, still there. Anything else gets the
        # same answer, so it never tells whether an id exists elsewhere.
        if reply_to is not None and not ChatMessage.objects.filter(pk=reply_to, couple_id=couple_id).exists():
            raise Invalid("That message was deleted.")
        if locked:
            chat_key, body = keys.check(couple_id, key, data)
        elif keys.ready(couple_id):
            raise KeysChanged()  # Never the older way again once both can lock.
        else:
            chat_key, body = None, crypto.encrypt(text.strip())
        message = ChatMessage.objects.create(
            couple_id=couple_id, author=user, body=body, chat_key=chat_key, request_id=request_id,
            replies_to=reply_to,
        )
        # "<name> sent you a message" (never the text), stored for later.
        notifications.notify_partner(user, couple_id, notifications.CHAT)
        transaction.on_commit(partial(notify_couple, couple_id, {"type": "chat.message", "id": message.pk}))
    return message


def message_for(user, couple_id, message_id):
    """One message as this user may see it; None if it no longer exists."""
    membership(user, couple_id)
    message = ChatMessage.objects.filter(pk=message_id, couple_id=couple_id).prefetch_related("reactions").first()
    return serialize(message, user, _originals(couple_id, [message]), _slots(couple_id)) if message else None


def history(user, couple_id, before=None):
    """The PAGE_SIZE messages before `before` (a message id), oldest first.
    The latest page also says who the partner is and what's unread."""
    member = membership(user, couple_id)
    messages = ChatMessage.objects.filter(couple_id=couple_id)
    if before is not None:
        if type(before) is not int or before < 1:
            raise Invalid("Bad history cursor.")
        messages = messages.filter(pk__lt=before)
    page = list(messages.order_by("-id").prefetch_related("reactions")[: PAGE_SIZE + 1])
    shown = page[:PAGE_SIZE]
    originals, slots = _originals(couple_id, shown), _slots(couple_id)
    result = {
        "messages": [serialize(m, user, originals, slots) for m in reversed(shown)],
        "has_more": len(page) > PAGE_SIZE,
    }
    if before is None:
        unread = ChatMessage.objects.filter(couple_id=couple_id).exclude(author=user)
        if member.chat_read_up_to is not None:
            unread = unread.filter(pk__gt=member.chat_read_up_to)
        partner = (Membership.objects.active().filter(couple_id=couple_id).exclude(user=user)
                   .select_related("user").first())
        result.update(lastRead=member.chat_read_up_to, unread=unread.count(),
                      partner=partner.user.name_in(couple_id) if partner else user.nobody_in(couple_id),
                      # Your messages up to this id show as "Seen".
                      partnerReadUpTo=partner.chat_read_up_to if partner else None)
    return result


def mark_read(user, couple_id, up_to):
    """Move this member's read marker forward to `up_to` (a message id),
    never back and never past the newest message."""
    if type(up_to) is not int or up_to < 1:
        raise Invalid("Bad read marker.")
    with transaction.atomic():
        member = membership(user, couple_id, lock=True)
        newest = ChatMessage.objects.filter(couple_id=couple_id).order_by("-id").values_list("pk", flat=True).first()
        if newest is None:
            return
        up_to = min(up_to, newest)
        if member.chat_read_up_to is not None and up_to <= member.chat_read_up_to:
            return
        member.chat_read_up_to = up_to
        member.save(update_fields=["chat_read_up_to"])
        notifications.mark_read(user, kind=notifications.CHAT, couple_id=couple_id)
        transaction.on_commit(partial(notify_reader, user.pk, couple_id, {"type": "chat.read", "upTo": up_to}))
        # Read receipts: the partner's messages up to here are now "Seen".
        transaction.on_commit(partial(notify_couple, couple_id, {"type": "chat.seen", "user": user.pk, "upTo": up_to}))


def delete(user, couple_id, message_id):
    """Delete your own message for both of you. The row is removed."""
    if type(message_id) is not int:
        raise Invalid("That message doesn't exist.")
    with transaction.atomic():
        membership(user, couple_id, lock=True)
        message = ChatMessage.objects.select_for_update().filter(pk=message_id, couple_id=couple_id).first()
        if message is None:
            raise Invalid("That message doesn't exist.")
        if message.author_id != user.pk:
            raise Invalid("You can only delete your own messages.")
        message.delete()
        transaction.on_commit(partial(notify_couple, couple_id, {"type": "chat.deleted", "id": message_id}))


def react(user, couple_id, message_id, emoji):
    """Set (or with emoji=None, remove) this person's one reaction to a
    message in their couple's chat."""
    if type(message_id) is not int:
        raise Invalid("That message doesn't exist.")
    if emoji is not None and not is_single_emoji(emoji):
        raise Invalid("Pick a single emoji.")
    with transaction.atomic():
        membership(user, couple_id, lock=True)
        message = ChatMessage.objects.filter(pk=message_id, couple_id=couple_id).first()
        if message is None:
            raise Invalid("That message doesn't exist.")
        if emoji is None:
            ChatReaction.objects.filter(message=message, user=user).delete()
        else:
            ChatReaction.objects.update_or_create(message=message, user=user, defaults={"emoji": emoji})
        transaction.on_commit(partial(notify_couple, couple_id, {"type": "chat.reaction", "id": message_id}))


QUOTE_LENGTH = 80


def _originals(couple_id, messages):
    """{id: message} for the earlier messages these reply to, in one query."""
    ids = {m.replies_to for m in messages if m is not None and m.replies_to}
    return ChatMessage.objects.filter(couple_id=couple_id, pk__in=ids).in_bulk() if ids else {}


def _slots(couple_id):
    """{user id: 1 or 2}: who wrote a locked message, as the phones say it."""
    return dict(Membership.objects.filter(couple_id=couple_id).values_list("user_id", "slot"))


def _locked(message, slots):
    """A locked message as it was handed in, for the phones to open."""
    return {"key": str(message.chat_key), "data": message.body, "by": slots.get(message.author_id),
            "ref": f"m:{message.pk}" if message.sealed_later else f"r:{message.request_id}"}


def _quote(original_id, original, viewer, slots):
    """A reply's quote, worked out when shown and never stored: whose the
    earlier message is and its first line, or that it's gone. The phone
    works out the first line of a locked one."""
    if original is None:
        return {"id": original_id, "gone": True}
    if original.chat_key:
        return {"id": original_id, "fromYou": original.author_id == viewer.pk, "preview": "",
                "locked": _locked(original, slots)}
    text = crypto.decrypt(original.body)
    first = (text if text is not None else crypto.UNREADABLE).strip().splitlines()[0].strip()
    if len(first) > QUOTE_LENGTH:
        first = first[:QUOTE_LENGTH] + "…"
    return {"id": original_id, "fromYou": original.author_id == viewer.pk, "preview": first}


def serialize(message, viewer, originals=None, slots=None):
    slots = slots or {}
    # A page from before this shows the words here; every newer one opens it.
    text = "Reload the page to read this." if message.chat_key else crypto.decrypt(message.body)
    shown = {
        "id": message.pk,
        "mine": message.author_id == viewer.pk,
        "text": text if text is not None else crypto.UNREADABLE,
        "unreadable": text is None,
        "sentAt": message.created_at.isoformat(),
        "reactions": {"mine": None, "partner": None},
    }
    if message.chat_key:
        shown["locked"] = _locked(message, slots)
    for reaction in message.reactions.all():
        shown["reactions"]["mine" if reaction.user_id == viewer.pk else "partner"] = reaction.emoji
    if shown["mine"] and message.request_id:
        shown["requestId"] = str(message.request_id)  # Lets the sender match it.
    if message.replies_to:
        shown["replyTo"] = _quote(message.replies_to, (originals or {}).get(message.replies_to), viewer, slots)
    return shown


def notify_couple(couple_id, event):
    layer = get_channel_layer()
    if layer is not None:
        async_to_sync(layer.group_send)(chat_group_name(couple_id), event)


def partner_presence(user, couple_id):
    """Where the partner is: online (and where) from the live connections,
    otherwise when they were last seen."""
    membership(user, couple_id)
    partner = Membership.objects.active().filter(couple_id=couple_id).exclude(user=user).first()
    if partner is None:
        return {"online": False, "where": None, "lastSeen": None}
    live = presence.status(partner.user_id, couple_id)
    seen = partner.last_seen_at.isoformat() if partner.last_seen_at and not live["online"] else None
    return {**live, "lastSeen": seen}


def mark_seen(user, couple_id):
    """Store "last seen" when a member's last chat connection closes."""
    Membership.objects.active().filter(user=user, couple_id=couple_id).update(last_seen_at=timezone.now())


def notify_reader(user_id, couple_id, event):
    layer = get_channel_layer()
    if layer is not None:
        async_to_sync(layer.group_send)(chat_reader_group_name(user_id, couple_id), event)


def notify_chat_closed(couple_id):
    notify_couple(couple_id, {"type": "chat.closed"})


def _uuid_or_none(value):
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise Invalid("Bad request id.") from None
