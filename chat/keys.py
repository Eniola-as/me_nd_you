"""End-to-end encrypted chat (owner, 2026-12-24: "do like WhatsApp"). The
phones do all the locking (static/js/chat-keys.js). This only keeps what
they hand over: public keys, and chat keys that are already locked for one
device each. Nothing here can open a message.

- Every phone or browser makes its own key pair (ChatDevice).
- A chat key (ChatKey) locks the messages. There's a copy of it for every
  device of both people, their password backups included. A phone that has a
  key makes the copies a new phone lacks, by itself.
- Until both people have opened the app since this came, messages are sent
  the older way (chat.crypto), because there's nobody to lock them for yet.
  After that the server refuses anything that isn't locked."""

import base64
import binascii
import hashlib
import uuid

from django.db import transaction
from django.utils import timezone

from couples.models import Membership

from .models import ChatDevice, ChatKey, ChatKeyCopy, ChatMessage

MAX_PHONES = 6  # Per person; the one unused for longest makes room.
MAX_COPIES = 40  # In one message.
MAX_SEALED = 6_000  # Characters: 1,000 of any emoji, locked.
SEAL_BATCH = 10


def _invalid(text):
    from .services import Invalid

    return Invalid(text)


def _ref(value):
    try:
        return uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        raise _invalid("Bad key.") from None


def _packed(value, most, least=1, exactly=None):
    """Base64 text of a sensible size, as it came."""
    if not isinstance(value, str) or not least <= len(value) <= most:
        raise _invalid("Bad key.")
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise _invalid("Bad key.") from None
    if exactly is not None and len(raw) != exactly:
        raise _invalid("Bad key.")
    return value


def _public(value):
    return _packed(value, 100, exactly=65)  # An uncompressed P-256 point.


def devices(couple_id):
    members = Membership.objects.active().filter(couple_id=couple_id).values("user_id")
    return ChatDevice.objects.filter(user__in=members)


def ready(couple_id):
    """Both people have a phone that can open locked messages."""
    members = Membership.objects.active().filter(couple_id=couple_id).count()
    phones = devices(couple_id).filter(kind=ChatDevice.PHONE).values("user_id").distinct().count()
    return members == 2 and phones == 2


def hello(user, couple_id, ref, public):
    """This phone is here: note it, or that it's back. True if it lacks a
    key of this chat, so the others should hear of it."""
    from . import services

    ref, public = _ref(ref), _public(public)
    now = timezone.now()
    with transaction.atomic():
        services.membership(user, couple_id, lock=True)
        known = ChatDevice.objects.filter(ref=ref).first()
        if known is not None:
            if known.user_id != user.pk or known.public != public or known.kind != ChatDevice.PHONE:
                raise _invalid("Bad key.")
            ChatDevice.objects.filter(pk=known.pk).update(last_seen_at=now)
            return ChatKey.objects.filter(couple_id=couple_id).exclude(copies__device=known).exists()
        phones = ChatDevice.objects.filter(user=user, kind=ChatDevice.PHONE).order_by("-last_seen_at", "-pk")
        for old in phones[MAX_PHONES - 1:]:
            old.delete()
        ChatDevice.objects.create(user=user, ref=ref, public=public, last_seen_at=now)
    return True


def keep_backup(user, couple_id, ref, public, secret):
    """The person's backup, in place of any earlier one."""
    from . import services

    ref, public, secret = _ref(ref), _public(public), _packed(secret, 600, least=100)
    with transaction.atomic():
        services.membership(user, couple_id, lock=True)
        ChatDevice.objects.filter(user=user, kind=ChatDevice.BACKUP).delete()
        if ChatDevice.objects.filter(ref=ref).exists():
            raise _invalid("Bad key.")
        ChatDevice.objects.create(user=user, ref=ref, public=public, secret=secret, kind=ChatDevice.BACKUP,
                                  last_seen_at=timezone.now())


def shown(user, couple_id, ref):
    """What this phone needs: who the devices are, which device has which
    key, its own copies and its person's backup."""
    from . import services

    member = services.membership(user, couple_id)
    ref = _ref(ref)
    all_devices = list(devices(couple_id).order_by("pk"))
    names = {d.pk: str(d.ref) for d in all_devices}
    keys = list(ChatKey.objects.filter(couple_id=couple_id))
    has = {k.pk: [] for k in keys}
    mine = {d.pk for d in all_devices
            if d.user_id == user.pk and (d.ref == ref or d.kind == ChatDevice.BACKUP)}
    refs = {k.pk: str(k.ref) for k in keys}
    copies = []
    for copy in ChatKeyCopy.objects.filter(key__in=keys, device__in=all_devices):
        has[copy.key_id].append(names[copy.device_id])
        if copy.device_id in mine:
            copies.append({"key": refs[copy.key_id], "device": names[copy.device_id],
                           "from": copy.made_with, "data": copy.data})
    backup = next((d for d in all_devices if d.user_id == user.pk and d.kind == ChatDevice.BACKUP), None)
    return {
        "ready": ready(couple_id),
        "you": member.slot,
        "devices": [{"id": names[d.pk], "mine": d.user_id == user.pk, "kind": d.kind, "public": d.public,
                     "addedAt": d.added_at.isoformat()} for d in all_devices],
        "keys": [{"id": refs[k.pk], "has": has[k.pk]} for k in keys],
        "copies": copies,
        "backup": {"id": str(backup.ref), "secret": backup.secret} if backup else None,
    }


def _copies(couple_id, copies):
    """[(device, made_with, data)] for the devices named; the rest have
    gone meanwhile and are left out."""
    if not isinstance(copies, list) or not 1 <= len(copies) <= MAX_COPIES or not all(isinstance(c, dict) for c in copies):
        raise _invalid("Bad key.")
    known = {str(d.ref): d for d in devices(couple_id)}
    return [(known[c["device"]], _public(c.get("from")), _packed(c.get("data"), 200, least=60), c)
            for c in copies if isinstance(c.get("device"), str) and c["device"] in known]


def add_key(user, couple_id, ref, copies):
    """A new chat key, with a copy for every device there is."""
    from . import services

    ref = _ref(ref)
    with transaction.atomic():
        services.membership(user, couple_id, lock=True)
        if ChatKey.objects.filter(ref=ref).exists():
            return
        rows = _copies(couple_id, copies)
        if {d.pk for d, *_ in rows} != set(devices(couple_id).values_list("pk", flat=True)):
            raise services.KeysChanged()
        key = ChatKey.objects.create(couple_id=couple_id, ref=ref)
        ChatKeyCopy.objects.bulk_create([ChatKeyCopy(key=key, device=d, made_with=f, data=x) for d, f, x, _ in rows])


def share(user, couple_id, copies):
    """Copies that devices lacked, made by a phone that has the keys."""
    from . import services

    with transaction.atomic():
        services.membership(user, couple_id, lock=True)
        keys = {str(k.ref): k for k in ChatKey.objects.filter(couple_id=couple_id)}
        ChatKeyCopy.objects.bulk_create(
            [ChatKeyCopy(key=keys[c["key"]], device=d, made_with=f, data=x)
             for d, f, x, c in _copies(couple_id, copies) if isinstance(c.get("key"), str) and c["key"] in keys],
            ignore_conflicts=True)


def check(couple_id, ref, data):
    """A locked message can be stored: its key is this chat's, and every
    device has a copy, so nobody gets a message they can't open."""
    from . import services

    ref, data = _ref(ref), _packed(data, MAX_SEALED, least=40)
    key = ChatKey.objects.filter(couple_id=couple_id, ref=ref).first()
    if key is None or devices(couple_id).exclude(copies__key=key).exists():
        raise services.KeysChanged()
    return ref, data


def older(user, couple_id):
    """Some of this person's messages from before, for their phone to lock."""
    from . import crypto, services

    services.membership(user, couple_id)
    if not ready(couple_id):
        return []
    rows = ChatMessage.objects.filter(couple_id=couple_id, author=user, chat_key=None).order_by("-pk")
    found = []
    for row in rows.iterator(chunk_size=50):
        text = crypto.decrypt(row.body)
        if text is not None:  # One nobody can open any more stays as it is.
            found.append({"id": row.pk, "text": text})
        if len(found) == SEAL_BATCH:
            break
    return found


def seal(user, couple_id, items):
    """Swap this person's own older messages for locked ones."""
    from . import services

    if not isinstance(items, list) or not 1 <= len(items) <= SEAL_BATCH or not all(isinstance(i, dict) for i in items):
        raise _invalid("Bad key.")
    with transaction.atomic():
        services.membership(user, couple_id, lock=True)
        if not ready(couple_id):
            raise services.KeysChanged()
        for item in items:
            if type(item.get("id")) is not int:
                raise _invalid("Bad key.")
            ref, data = check(couple_id, item.get("key"), item.get("data"))
            ChatMessage.objects.filter(pk=item["id"], couple_id=couple_id, author=user, chat_key=None).update(
                chat_key=ref, body=data, sealed_later=True)


def mark(email):
    """The account's own salt for its backup, worked out the same way as on
    the sign-in page (static/js/chat-keys.js markOf)."""
    digest = hashlib.sha256(f"me-you chat backup|{email.strip().lower()}".encode()).digest()
    return base64.b64encode(digest).decode()
