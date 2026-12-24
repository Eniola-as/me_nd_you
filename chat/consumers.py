"""WebSocket for a couple's private chat (/ws/s/<space id>/chat/).

Protocol (JSON):
- server -> client on connect: {"type": "history", "messages": [...],
  "has_more": bool}, the latest messages, oldest first.
- client -> server:
  {"type": "send", "text": "...", "requestId": "<uuid>", "replyTo": n}
  (replyTo optional: an earlier message in this chat; the message then
  carries a quote, "replyTo": {"id", "fromYou", "preview"} or {"id", "gone"})
  {"type": "delete", "id": n}  (your own messages only)
  {"type": "history", "before": n}  (older messages)
  {"type": "read", "upTo": n}  (moves your unread marker forward; your
  other connections get {"type": "read"}, your partner {"type": "seen"})
  {"type": "presence", "where": "space" | "menu" | "play:<mode>"}
  {"type": "typing"}  (never stored)
  {"type": "react", "id": n, "emoji": "<one emoji>" | null}
- keys for end-to-end encryption (chat.keys, static/js/chat-keys.js):
  {"type": "device", "id", "public"}  (this phone; answered with
  {"type": "keys", ...}), {"type": "backup", "id", "public", "secret"},
  {"type": "key", "id", "copies": [...]}, {"type": "share", "copies"},
  {"type": "older"} (answered with {"type": "older", "items"}) and
  {"type": "seal", "items"}. A locked "send" has "key" and "data" in place
  of "text". Everyone's phones get {"type": "keys-changed"} when a device or
  a copy was added, and ask again.
- server -> one member about the other: {"type": "presence", "partner":
  {"online": bool, "where": ..., "lastSeen": iso | null}},
  {"type": "typing"} and {"type": "seen", "upTo": n} (read receipts: your
  messages up to n are "Seen"; also in the history as partnerReadUpTo).
- server -> both members: {"type": "message", "message": {...}} and
  {"type": "deleted", "id": n}.
- server -> sender only: {"type": "error", "reason": "invalid" |
  "rate_limited" | "unavailable" | "forbidden" | "keys", "requestId": ..., "detail":
  ...}. "forbidden" closes the connection.

Membership is re-checked on every message and every broadcast, so a member
who leaves gets nothing more. Closing the couple or resetting a password
closes the connection at once.
"""

import json

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer

from play import flood
from play.groups import mode_group_name, user_group_name

from . import presence

MAX_MESSAGE_CHARS = 5_000
MAX_LOCKED_CHARS = 64_000  # Keys, and ten older messages at once.
FORBIDDEN_CLOSE_CODE = 4403


@database_sync_to_async
def open_chat(user, space_id):
    """(space id, history) if the user is a member of this space; else None,
    the same whatever the reason."""
    from django.http import Http404

    from couples.access import space_for

    from . import services

    try:
        couple_id = space_for(user, space_id).couple_id
    except Http404:
        return None
    try:
        return couple_id, services.history(user, couple_id)
    except services.Forbidden:
        return None


@database_sync_to_async
def call(function, *args):
    return function(*args)


class ChatConsumer(AsyncWebsocketConsumer):
    couple_id = None
    group = None
    user_group = None
    reader_group = None
    mode_group = None
    counted = False
    told = False

    async def connect(self):
        from .groups import chat_group_name, chat_reader_group_name

        self.user = self.scope.get("user")
        if not getattr(self.user, "is_authenticated", False) or not flood.opened(self.user.pk):
            await self.close()
            return
        self.counted, self.allowance = True, flood.Allowance()
        opened = await open_chat(self.user, self.scope["url_route"]["kwargs"]["space_id"])
        if opened is None:
            await self.close()
            return
        self.couple_id, history = opened
        self.group = chat_group_name(self.couple_id)
        self.user_group = user_group_name(self.user.pk)
        self.reader_group = chat_reader_group_name(self.user.pk, self.couple_id)
        self.mode_group = mode_group_name(self.user.pk, self.couple_id)
        for group in (self.group, self.user_group, self.reader_group, self.mode_group):
            await self.channel_layer.group_add(group, self.channel_name)
        await self.accept()
        await self.send_json({"type": "history", "initial": True, **history})
        presence.join(self.user.pk, self.couple_id, self.channel_name)
        await self.announce()
        await self.send_partner_presence()

    async def disconnect(self, close_code):
        if self.counted:
            self.counted = False
            flood.closed(self.user.pk)
        for group in (self.group, self.user_group, self.reader_group, self.mode_group):
            if group:
                await self.channel_layer.group_discard(group, self.channel_name)
        if self.couple_id:
            from . import services

            # Another open connection may still say where they are.
            if presence.leave(self.user.pk, self.couple_id, self.channel_name):
                await call(services.mark_seen, self.user, self.couple_id)
            await self.announce()

    async def receive(self, text_data=None, bytes_data=None):
        from . import crypto, services

        if not self.allowance.take():
            await self.send_error("rate_limited", detail="That's a lot at once. Wait a moment.")
            if self.allowance.spent:
                await self.close(code=flood.CLOSE_CODE)
            return
        message = _parse(text_data)
        if message is None:
            await self.send_error("invalid", detail="Unrecognised message.")
            return
        request_id = message.get("requestId") if isinstance(message.get("requestId"), str) else None
        try:
            if message["type"] == "send":
                await call(services.send, self.user, self.couple_id, message.get("text"), message.get("requestId"),
                           message.get("replyTo"), message.get("key"), message.get("data"))
            elif message["type"] in KEY_MESSAGES:
                await self.receive_keys(message)
            elif message["type"] == "delete":
                await call(services.delete, self.user, self.couple_id, message.get("id"))
            elif message["type"] == "presence":
                if not presence.valid_where(message.get("where")):
                    raise services.Invalid("Unknown place.")
                await call(services.membership, self.user, self.couple_id)
                presence.update(self.user.pk, self.couple_id, self.channel_name, message["where"])
                await self.announce()
            elif message["type"] == "typing":
                await call(services.membership, self.user, self.couple_id)
                await self.channel_layer.group_send(self.group, {"type": "chat.typing", "user": self.user.pk})
            elif message["type"] == "react":
                await call(services.react, self.user, self.couple_id, message.get("id"), message.get("emoji"))
            elif message["type"] == "read":
                await call(services.mark_read, self.user, self.couple_id, message.get("upTo"))
            elif message["type"] == "history":
                older = await call(services.history, self.user, self.couple_id, message.get("before"))
                await self.send_json({"type": "history", **older})
        except services.Forbidden:
            await self.revoke(request_id)
        except services.KeysChanged:
            await self.send_error("keys", request_id, "Reload the page to send this.")
        except services.RateLimited as error:
            await self.send_error("rate_limited", request_id, str(error))
        except services.Invalid as error:
            await self.send_error("invalid", request_id, str(error))
        except crypto.ChatKeyMissing:
            await self.send_error("unavailable", request_id, "Chat isn't set up on this server yet.")

    async def receive_keys(self, message):
        from . import keys

        me, kind, changed = (self.user, self.couple_id), message["type"], True
        if kind == "device":
            # Told once per connection, or two phones that both lack a key
            # would keep answering each other.
            changed = await call(keys.hello, *me, message.get("id"), message.get("public")) and not self.told
            self.told = True
            await self.send_json({"type": "keys", **await call(keys.shown, *me, message.get("id"))})
        elif kind == "backup":
            await call(keys.keep_backup, *me, message.get("id"), message.get("public"), message.get("secret"))
        elif kind == "key":
            await call(keys.add_key, *me, message.get("id"), message.get("copies"))
        elif kind == "share":
            await call(keys.share, *me, message.get("copies"))
        elif kind == "older":
            changed = False
            await self.send_json({"type": "older", "items": await call(keys.older, *me)})
        elif kind == "seal":
            changed = False
            await call(keys.seal, *me, message.get("items"))
            await self.send_json({"type": "sealed"})
        if changed:
            await self.channel_layer.group_send(self.group, {"type": "chat.keys"})

    async def chat_keys(self, event):
        await self.send_json({"type": "keys-changed"})

    # Broadcasts carry only ids; each connection re-checks its own user's
    # membership before sending anything.
    async def chat_message(self, event):
        from . import crypto, services

        try:
            shown = await call(services.message_for, self.user, self.couple_id, event["id"])
        except services.Forbidden:
            await self.revoke()
            return
        except crypto.ChatKeyMissing:
            return
        if shown is not None:
            await self.send_json({"type": "message", "message": shown})

    async def chat_reaction(self, event):
        """A reaction changed: resend the message as this user sees it."""
        await self.chat_message(event)

    async def chat_deleted(self, event):
        from . import services

        try:
            await call(services.membership, self.user, self.couple_id)
        except services.Forbidden:
            await self.revoke()
            return
        await self.send_json({"type": "deleted", "id": event["id"]})

    async def chat_presence(self, event):
        """The other member's presence changed: send them as this user may
        see them (membership re-checked)."""
        if event["user"] != self.user.pk:
            await self.send_partner_presence()

    async def chat_typing(self, event):
        from . import services

        if event["user"] == self.user.pk:
            return
        try:
            await call(services.membership, self.user, self.couple_id)
        except services.Forbidden:
            await self.revoke()
            return
        await self.send_json({"type": "typing"})

    async def announce(self):
        await self.channel_layer.group_send(self.group, {"type": "chat.presence", "user": self.user.pk})

    async def send_partner_presence(self):
        from . import services

        try:
            partner = await call(services.partner_presence, self.user, self.couple_id)
        except services.Forbidden:
            await self.revoke()
            return
        await self.send_json({"type": "presence", "partner": partner})

    async def chat_read(self, event):
        await self.send_json({"type": "read", "upTo": event["upTo"]})

    async def chat_seen(self, event):
        """The partner read up to a message: yours up to it are "Seen".
        A reader's own connections ignore it (they get chat.read)."""
        from . import services

        if event["user"] == self.user.pk:
            return
        try:
            await call(services.membership, self.user, self.couple_id)
        except services.Forbidden:
            await self.revoke()
            return
        await self.send_json({"type": "seen", "upTo": event["upTo"]})

    async def couple_mode(self, event):
        """The couple's game mode started, changed, or a switch was asked
        for, answered or cancelled (play.modes)."""
        await self.send_json({"type": "mode", **{k: v for k, v in event.items() if k != "type"}})

    async def daily_update(self, event):
        """Something happened to the space's Daily Question (play.daily): only
        what and which day, never anyone's words. Pages fetch what they may see."""
        await self.send_json({"type": "daily", "event": event["event"], "date": event["date"]})

    async def chat_closed(self, event):
        await self.revoke()

    async def user_signed_out(self, event):
        await self.revoke()

    async def send_json(self, data):
        await self.send(text_data=json.dumps(data))

    async def send_error(self, reason, request_id=None, detail=""):
        await self.send_json({"type": "error", "reason": reason, "requestId": request_id, "detail": detail})

    async def revoke(self, request_id=None):
        await self.send_error("forbidden", request_id, "You no longer have access to this chat.")
        await self.close(code=FORBIDDEN_CLOSE_CODE)


KEY_MESSAGES = {"device", "backup", "key", "share", "older", "seal"}


def _parse(text_data):
    if text_data is None or len(text_data) > MAX_LOCKED_CHARS:
        return None
    try:
        message = json.loads(text_data)
    except ValueError:
        return None
    if not isinstance(message, dict) or message.get("type") not in {"send", "delete", "history", "read", "presence", "typing", "react", *KEY_MESSAGES}:
        return None
    if len(text_data) > MAX_MESSAGE_CHARS and message["type"] not in KEY_MESSAGES and "data" not in message:
        return None
    return message
