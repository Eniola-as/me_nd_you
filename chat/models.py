from django.conf import settings
from django.db import models
from django.db.models import Q

from couples.models import Couple


class ChatMessage(models.Model):
    """One message in a couple's private chat. Only the two active members
    can read it (chat.services); while the couple is closed nobody can, and
    it isn't in the admin."""

    couple = models.ForeignKey(Couple, on_delete=models.CASCADE, related_name="chat_messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    # A Fernet token (chat.crypto), never the plain text.
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    # The sender's id for the request, so a retried send is saved once.
    request_id = models.UUIDField(null=True, blank=True)
    # A reply: the id of the earlier message in the same chat (owner,
    # 2026-11-27). Only the id, never its text; it stays if that message is
    # deleted, so the reply can say "Message no longer available".
    replies_to = models.BigIntegerField(null=True, blank=True)
    # End-to-end encrypted (chat.keys, 2026-12-24): the id of the ChatKey the
    # phones used. `body` is then sealed by the sender's phone and the server
    # can't open it. Empty: an older message, a Fernet token as above.
    chat_key = models.UUIDField(null=True, blank=True)
    # Sealed afterwards, by its author's phone, from an older message.
    sealed_later = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["author", "request_id"],
                condition=Q(request_id__isnull=False),
                name="chat_message_sent_once",
            ),
        ]
        indexes = [models.Index(fields=["couple", "id"], name="chat_message_couple_order")]


class ChatReaction(models.Model):
    """One person's reaction (a single emoji) to a chat message. Not
    encrypted: it's one emoji. Deleted with its message."""

    message = models.ForeignKey(ChatMessage, on_delete=models.CASCADE, related_name="reactions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    emoji = models.CharField(max_length=32)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["message", "user"], name="chat_one_reaction_per_person"),
        ]


class ChatDevice(models.Model):
    """A phone or browser someone uses the chat on. It made its own key pair
    and only the public half is here; the private half never leaves it. Or
    their backup: a key pair whose private half is stored here locked with
    their password (static/js/chat-keys.js), so a new phone can open it."""

    PHONE, BACKUP = "phone", "backup"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    ref = models.UUIDField(unique=True)
    kind = models.CharField(max_length=6, choices=[(PHONE, "Phone"), (BACKUP, "Backup")], default=PHONE)
    public = models.CharField(max_length=100)
    secret = models.CharField(max_length=600, blank=True)  # A backup's locked private half.
    added_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField()


class ChatKey(models.Model):
    """One key of a space's chat. The key itself is never here: only copies
    of it, each locked for one device (ChatKeyCopy)."""

    couple = models.ForeignKey(Couple, on_delete=models.CASCADE, related_name="chat_keys")
    ref = models.UUIDField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class ChatKeyCopy(models.Model):
    """A chat key, locked so that only one device can open it."""

    key = models.ForeignKey(ChatKey, on_delete=models.CASCADE, related_name="copies")
    device = models.ForeignKey(ChatDevice, on_delete=models.CASCADE, related_name="copies")
    made_with = models.CharField(max_length=100)  # The public half of the device that locked it.
    data = models.CharField(max_length=200)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["key", "device"], name="chat_one_copy_per_device")]
