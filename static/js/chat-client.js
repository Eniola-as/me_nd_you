// Client for the couple's private chat (chat.consumers.ChatConsumer). The
// server holds the messages; this keeps the list the page shows, the
// unread count for the badge, and messages still being sent. Reconnecting
// and the offline queue come from socket-client.js; the server sends the
// latest messages again on every (re)connection.
(function (root) {
  const socketModule =
    typeof module === "object" && module.exports ? require("./socket-client.js") : root;

  function defaultRequestId() {
    if (root.crypto && root.crypto.randomUUID) return root.crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
      const r = (Math.random() * 16) | 0;
      return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
    });
  }

  const TYPING_EVERY_MS = 3000; // Send "typing" at most this often.
  const TYPING_SHOWN_MS = 5000; // Show the partner as typing this long.
  const QUOTE_LENGTH = 80; // A reply's quote: the first line, at most this long (as chat.services).

  function createChatClient({
    url,
    onChange = () => {},
    // The couple's game-mode notices (play.modes), for the page to show.
    onMode = () => {},
    newRequestId = defaultRequestId,
    // Where this page is, for the partner's presence line: "space",
    // "menu" or "play:<mode>". Sent on every (re)connection.
    where = null,
    now = () => Date.now(),
    // End-to-end encryption (static/js/chat-keys.js); null: this browser can't.
    keys = null,
    ...socketOptions
  }) {
    let messages = []; // From the server, sorted by id.
    let pending = []; // { requestId, text, failed }, shown after messages.
    let hasMore = false;
    let unread = 0;
    let lastRead = null;
    let partner = "";
    let open = false;
    // Messages count as read only while the panel is open AND the page is
    // on screen (the widget reports visibility changes).
    let visible = true;
    // The newest message the partner has read: yours up to it are "Seen".
    let partnerReadUpTo = null;
    let closed = false;
    let error = null;
    let connected = false;
    // Your reaction taps not yet confirmed: message id -> { emoji, requestId }.
    // Shown straight away; the server's copy confirms, an error undoes.
    const pendingReactions = new Map();
    let presence = { online: false, where: null, lastSeen: null };
    // Replying (owner, 2026-11-27): { id, mine, preview } of the message the
    // next send answers; only its id goes to the server.
    let replyingTo = null;
    // Jumping to a quoted message: { id, status: "loading" | "found" | "missing" }.
    let jump = null;
    let partnerTypingUntil = 0;
    let lastTypingSent = -Infinity;
    const schedule = socketOptions.schedule || ((fn, ms) => setTimeout(fn, ms));

    // Locking and opening take a moment, so they happen one after another.
    const opened = new Map(); // Message id -> { data, text }, once opened.
    let turn = keys ? keys.start().catch(() => { keys = null; }) : Promise.resolve();
    const inTurn = (work) => {
      turn = turn.then(work).catch((e) => console.error("Chat encryption:", e));
      return turn;
    };
    let sealing = null; // Locking your own older messages: "asked", "done" or null.
    let sealTries = 0;

    const socket = socketModule.createSocketClient({
      url,
      ...socketOptions,
      onMessage: handle,
      onOpen() {
        if (where) socket.send({ type: "presence", where });
        sealing = sealing === "done" ? sealing : null;
        askForKeys();
      },
      onGiveUp() {
        connected = false;
        error = "Chat is unavailable right now. Reload the page to try again.";
        onChange();
      },
    });

    function askForKeys() {
      if (keys) inTurn(() => keys && socket.send(keys.hello()));
    }

    const CLOSED_TO_US = keys ? "Waiting for this message. It opens once {name} opens Me & You."
      : "This browser can't open encrypted messages. Try another one.";

    // Open what's locked and not open yet; what can't be opened says why.
    async function openLocked() {
      for (const m of [...messages]) {
        if (m.locked) {
          const before = opened.get(m.id);
          if (!before || before.data !== m.locked.data) {
            const text = keys ? await keys.openMessage(m.locked) : null;
            if (typeof text === "string") opened.set(m.id, { data: m.locked.data, text });
            else if (text === false) opened.set(m.id, { data: m.locked.data, text: null });
          }
        }
        if (m.replyTo && m.replyTo.locked && !m.replyTo.preview) {
          const text = keys ? await keys.openMessage(m.replyTo.locked) : null;
          if (typeof text === "string") m.replyTo = { ...m.replyTo, preview: preview(text) };
        }
      }
    }
    function asShown(m) {
      if (!m.locked) return m;
      const found = opened.get(m.id);
      if (found && found.text !== null) return { ...m, text: found.text, unreadable: false };
      if (found) return { ...m, text: "This message can't be shown.", unreadable: true };
      const soon = keys && !keys.known;
      return { ...m, text: soon ? "…" : CLOSED_TO_US.replace("{name}", partner || "the other person"), unreadable: true };
    }

    // Hand a message over: locked if this chat is, once the keys are known.
    function handOver(p) {
      const extra = p.replyTo ? { replyTo: p.replyTo.id } : {};
      if (!keys) {
        socket.send({ type: "send", text: p.text, requestId: p.requestId, ...extra });
        return;
      }
      inTurn(async () => {
        p.held = Boolean(keys && !keys.known); // Goes when they arrive (sendHeld).
        if (p.held) return;
        const body = keys && keys.locked ? await keys.lockMessage(p.text, `r:${p.requestId}`) : { text: p.text };
        socket.send({ type: "send", ...body, requestId: p.requestId, ...extra });
      });
    }
    function sendHeld() {
      for (const p of pending) if (p.held && !p.failed) handOver(p);
    }

    // Your own messages from before this came: a few at a time, and only
    // once someone's backup could bring them back.
    function sealOlder() {
      if (!keys || !keys.locked || !keys.safe || sealing) return;
      sealing = "asked";
      socket.send({ type: "older" });
    }

    function newest() {
      return messages.length ? messages[messages.length - 1].id : null;
    }

    function upsert(list) {
      const byId = new Map(messages.map((m) => [m.id, m]));
      for (const m of list) byId.set(m.id, m);
      messages = [...byId.values()].sort((a, b) => a.id - b.id);
      if (list.some((m) => m.locked || (m.replyTo && m.replyTo.locked))) inTurn(openLocked).then(onChange);
    }

    function isUnread(m) {
      return !m.mine && (lastRead === null || m.id > lastRead);
    }

    function markRead() {
      const upTo = newest();
      unread = 0;
      if (upTo !== null && (lastRead === null || upTo > lastRead)) {
        lastRead = upTo;
        socket.send({ type: "read", upTo });
      }
    }

    function handle(data) {
      if (!data || typeof data !== "object") return;
      if (data.type === "history" && Array.isArray(data.messages)) {
        if (data.initial) {
          // The latest page after a (re)connect: anything in its range that
          // isn't in it was deleted meanwhile; older pages stay.
          const first = data.messages.length ? data.messages[0].id : Infinity;
          messages = messages.filter((m) => m.id < first);
          if (!data.messages.length) messages = [];
          hasMore = Boolean(data.has_more);
          lastRead = data.lastRead ?? null;
          unread = data.unread || 0;
          partner = data.partner || "";
          partnerReadUpTo = data.partnerReadUpTo ?? partnerReadUpTo;
          connected = true;
          upsert(data.messages);
          if (open && visible) markRead();
        } else {
          if (!data.has_more) hasMore = false;
          upsert(data.messages);
        }
        followJump();
      } else if (data.type === "presence" && data.partner) {
        presence = { online: Boolean(data.partner.online), where: data.partner.where ?? null,
                     lastSeen: data.partner.lastSeen ?? null };
      } else if (data.type === "typing") {
        partnerTypingUntil = now() + TYPING_SHOWN_MS;
        schedule(() => onChange(), TYPING_SHOWN_MS + 50);
      } else if (data.type === "message" && data.message) {
        const m = data.message;
        if (!m.mine) partnerTypingUntil = 0;
        const tapped = pendingReactions.get(m.id);
        if (tapped && m.reactions && m.reactions.mine === tapped.emoji) pendingReactions.delete(m.id);
        const known = messages.some((x) => x.id === m.id);
        if (m.requestId) pending = pending.filter((p) => p.requestId !== m.requestId);
        upsert([m]);
        if (!known && isUnread(m)) {
          if (open && visible) markRead();
          else unread++;
        }
      } else if (data.type === "deleted") {
        pendingReactions.delete(data.id);
        const gone = messages.find((m) => m.id === data.id);
        messages = messages.filter((m) => m.id !== data.id);
        if (gone && isUnread(gone) && unread > 0) unread--;
        // Quotes of it now say it's gone; a reply to it can't be sent.
        messages = messages.map((m) => (m.replyTo && m.replyTo.id === data.id
          ? { ...m, replyTo: { id: data.id, gone: true } } : m));
        if (replyingTo && replyingTo.id === data.id) {
          replyingTo = null;
          error = "That message was deleted.";
        }
      } else if (data.type === "keys-changed") {
        askForKeys();
        return;
      } else if (data.type === "keys") {
        if (!keys) return;
        inTurn(async () => {
          await keys.take(data);
          await openLocked();
        }).then(() => {
          sendHeld();
          sealOlder();
          onChange();
        });
        return;
      } else if (data.type === "older") {
        if (!data.items.length) {
          sealing = "done";
          return;
        }
        inTurn(async () => {
          const items = [];
          for (const m of data.items) items.push({ id: m.id, ...(await keys.lockMessage(m.text, `m:${m.id}`)) });
          socket.send({ type: "seal", items });
        });
        return;
      } else if (data.type === "sealed") {
        schedule(() => {
          sealing = null;
          sealOlder();
        }, 1500);
        return;
      } else if (data.type === "error" && data.reason === "keys" && keys) {
        // A phone came or went meanwhile: look again, then try once more.
        keys.keyMissing();
        const p = pending.find((x) => x.requestId === data.requestId);
        if (p) {
          p.tries = (p.tries || 0) + 1;
          p.held = p.tries < 4;
          p.failed = !p.held;
          if (p.failed) error = "That didn't send. Check your connection.";
        }
        if (!p && sealing === "asked" && ++sealTries < 5) sealing = null; // Those older ones: once more too.
        if (!p || p.held) askForKeys();
      } else if (data.type === "mode") {
        onMode(data);
      } else if (data.type === "seen" && Number.isInteger(data.upTo)) {
        // The partner read up to here; it only ever moves forward.
        if (partnerReadUpTo === null || data.upTo > partnerReadUpTo) partnerReadUpTo = data.upTo;
      } else if (data.type === "read" && Number.isInteger(data.upTo)) {
        if (lastRead === null || data.upTo > lastRead) lastRead = data.upTo;
        unread = messages.filter(isUnread).length;
      } else if (data.type === "error") {
        const refused = [...pendingReactions].find(([, tap]) => tap.requestId === data.requestId);
        if (refused) {
          // Only the latest tap per message is tracked, so an older one's
          // error can't undo a newer reaction.
          pendingReactions.delete(refused[0]);
          error = `Couldn't react: ${data.detail || "please try again."}`;
          onChange();
          return;
        }
        if (data.reason === "forbidden") {
          closed = true;
        } else {
          const failed = pending.find((p) => p.requestId === data.requestId);
          if (failed) failed.failed = true;
        }
        error = data.detail || "Something went wrong.";
      } else {
        return;
      }
      onChange();
    }

    function send(text) {
      const trimmed = typeof text === "string" ? text.trim() : "";
      if (!trimmed || closed) return false;
      const requestId = newRequestId();
      const reply = replyingTo;
      const p = { requestId, text: trimmed, failed: false,
                  replyTo: reply && { id: reply.id, fromYou: reply.mine, preview: reply.preview } };
      pending.push(p);
      error = null;
      handOver(p);
      replyingTo = null;
      onChange();
      return true;
    }

    // "Not sent": try the same message again (same id, so it can't be saved twice).
    function retry(requestId) {
      const p = pending.find((x) => x.requestId === requestId && x.failed);
      if (!p || closed) return;
      p.failed = false;
      p.tries = 0;
      error = null;
      handOver(p);
      onChange();
    }

    // The quote's text: the first line, shortened (as the server does).
    function preview(text) {
      const first = String(text || "").trim().split(/\r?\n/)[0].trim();
      return first.length > QUOTE_LENGTH ? `${first.slice(0, QUOTE_LENGTH)}…` : first;
    }

    function startReply(id) {
      const m = messages.map(asShown).find((x) => x.id === id);
      if (!m || (m.locked && m.unreadable)) return;
      replyingTo = { id: m.id, mine: Boolean(m.mine), preview: preview(m.text) };
      onChange();
    }

    function cancelReply() {
      replyingTo = null;
      onChange();
    }

    // Find a quoted message: load earlier pages until it's there, or the
    // start is reached (then it's missing: deleted).
    function jumpTo(id) {
      jump = { id, status: "loading" };
      followJump();
      onChange();
    }

    function followJump() {
      if (!jump || jump.status !== "loading") return;
      if (messages.some((m) => m.id === jump.id)) {
        jump = { id: jump.id, status: "found" };
      } else if (hasMore && messages.length && messages[0].id > jump.id) {
        loadOlder();
      } else {
        jump = { id: jump.id, status: "missing" };
      }
    }

    function clearJump() {
      jump = null;
      onChange();
    }

    function typing() {
      if (closed || now() - lastTypingSent < TYPING_EVERY_MS) return;
      lastTypingSent = now();
      socket.send({ type: "typing" });
    }

    function react(id, emoji) {
      const requestId = newRequestId();
      pendingReactions.set(id, { emoji, requestId });
      error = null;
      socket.send({ type: "react", id, emoji, requestId });
      onChange();
    }

    function remove(id) {
      socket.send({ type: "delete", id });
    }

    function loadOlder() {
      if (hasMore && messages.length) socket.send({ type: "history", before: messages[0].id });
    }

    // Everything you wrote here, oldest first, for "Save your messages".
    async function yours() {
      while (hasMore && !closed) {
        const before = messages[0].id;
        loadOlder();
        for (let i = 0; i < 100 && hasMore && messages[0].id === before; i++) await new Promise((r) => schedule(r, 100));
        if (messages[0].id === before && hasMore) break;
      }
      await inTurn(openLocked);
      return messages.map(asShown).filter((m) => m.mine && !m.unreadable).map((m) => ({ text: m.text, sentAt: m.sentAt }));
    }

    // The password was typed in the chat itself: make the backup with it.
    async function backUp(passwordKey) {
      if (!keys) return;
      await keys.passwordGiven(passwordKey);
      askForKeys();
    }

    function setOpen(value) {
      open = Boolean(value);
      if (open && visible) markRead();
      onChange();
    }

    function setVisible(value) {
      visible = Boolean(value);
      if (open && visible) markRead();
      onChange();
    }

    // Your own messages: "sending" until saved, "sent" once the server has
    // them, "seen" once the partner has read them. Theirs have no status.
    function statusOf(m) {
      if (!m.mine) return null;
      return partnerReadUpTo !== null && m.id <= partnerReadUpTo ? "seen" : "sent";
    }

    function disconnect() {
      connected = false;
      socket.close();
    }

    return {
      connect: () => socket.connect(),
      disconnect,
      send,
      retry,
      typing,
      react,
      remove,
      loadOlder,
      startReply,
      cancelReply,
      jumpTo,
      clearJump,
      yours,
      backUp,
      hand: (message) => socket.send(message),
      setOpen,
      setVisible,
      get state() {
        return {
          items: [
            ...messages.map(asShown).map((m) => {
              const tapped = pendingReactions.get(m.id);
              const reactions = tapped
                ? { ...(m.reactions || { mine: null, partner: null }), mine: tapped.emoji }
                : m.reactions;
              return { ...m, reactions, pending: false, failed: false, status: statusOf(m) };
            }),
            ...pending.map((p) => ({ id: null, requestId: p.requestId, text: p.text, mine: true, pending: true, failed: p.failed,
                                     status: "sending", ...(p.replyTo ? { replyTo: p.replyTo } : {}) })),
          ],
          hasMore,
          unread,
          partner,
          open,
          closed,
          connected,
          error,
          presence: { ...presence },
          partnerTyping: now() < partnerTypingUntil,
          replyingTo: replyingTo && { ...replyingTo },
          jump: jump && { ...jump },
          lock: keys && keys.known
            ? { on: keys.locked, waiting: keys.waiting, backedUp: keys.backedUp, newPhones: keys.newPhones } : null,
        };
      },
    };
  }

  if (typeof module === "object" && module.exports) {
    module.exports = { createChatClient };
  } else {
    root.createChatClient = createChatClient;
  }
})(typeof self !== "undefined" ? self : this);
