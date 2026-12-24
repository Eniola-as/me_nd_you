// End-to-end encryption between two people's phones (static/js/chat-keys.js
// and chat-client.js) against a small stand-in for the server (chat/keys.py)
// that, like it, only ever sees locked messages and locked keys.
const test = require("node:test");
const assert = require("node:assert/strict");
const { webcrypto } = require("node:crypto");
const { createCrypto, createKeyRing, watchPasswordForm } = require("../../static/js/chat-keys.js");
const { createChatClient } = require("../../static/js/chat-client.js");

const crypto = createCrypto(webcrypto);
const memory = () => {
  const kept = new Map();
  return { kept, get: async (n) => kept.get(n), set: async (n, v) => void kept.set(n, v), remove: async (n) => void kept.delete(n) };
};
const settle = async () => { for (let i = 0; i < 60; i++) await new Promise((r) => setTimeout(r, 2)); };

class Server {
  constructor() {
    this.devices = [];
    this.keys = [];
    this.copies = [];
    this.messages = [];
    this.links = new Set();
    this.log = []; // Everything it was ever handed.
  }
  get ready() {
    return new Set(this.devices.filter((d) => d.kind === "phone").map((d) => d.slot)).size === 2;
  }
  covers(key) {
    return this.devices.every((d) => this.copies.some((c) => c.key === key && c.device === d.id));
  }
  show(m, slot) {
    const locked = (x) => ({ key: x.key, data: x.data, by: x.slot, ref: x.sealed ? `m:${x.id}` : `r:${x.requestId}` });
    const original = m.replyTo && this.messages.find((x) => x.id === m.replyTo);
    return { id: m.id, mine: m.slot === slot, text: m.key ? "Reload the page to read this." : m.text, unreadable: false,
             sentAt: new Date(2026, 11, 24, 10, m.id).toISOString(), reactions: { mine: null, partner: null },
             ...(m.slot === slot ? { requestId: m.requestId } : {}), ...(m.key ? { locked: locked(m) } : {}),
             ...(original ? { replyTo: { id: original.id, fromYou: original.slot === slot, preview: original.key ? "" : original.text,
                                         ...(original.key ? { locked: locked(original) } : {}) } } : {}) };
  }
  all(message) { for (const l of this.links) l.push(message); }
  take(link, m) {
    this.log.push(JSON.stringify(m));
    const refuse = () => link.push({ type: "error", reason: "keys", requestId: m.requestId || null });
    if (m.type === "device") {
      if (!this.devices.some((d) => d.id === m.id)) {
        this.devices.push({ id: m.id, public: m.public, slot: link.slot, kind: "phone", addedAt: new Date().toISOString() });
      }
      const lacks = this.keys.some((k) => !this.copies.some((c) => c.key === k && c.device === m.id));
      if ((lacks || this.devices.length > 1) && !link.told) setTimeout(() => this.all({ type: "keys-changed" }));
      link.told = true;
      const backup = this.devices.find((d) => d.slot === link.slot && d.kind === "backup");
      const mine = new Set([m.id, backup && backup.id]);
      link.push({ type: "keys", ready: this.ready, you: link.slot,
                  devices: this.devices.map((d) => ({ id: d.id, public: d.public, kind: d.kind, mine: d.slot === link.slot, addedAt: d.addedAt })),
                  keys: this.keys.map((k) => ({ id: k, has: this.copies.filter((c) => c.key === k).map((c) => c.device) })),
                  copies: this.copies.filter((c) => mine.has(c.device)),
                  backup: backup ? { id: backup.id, secret: backup.secret } : null });
    } else if (m.type === "backup") {
      this.devices = this.devices.filter((d) => !(d.slot === link.slot && d.kind === "backup"));
      this.devices.push({ id: m.id, public: m.public, secret: m.secret, slot: link.slot, kind: "backup", addedAt: new Date().toISOString() });
      this.all({ type: "keys-changed" });
    } else if (m.type === "key") {
      if (!this.devices.every((d) => m.copies.some((c) => c.device === d.id))) return refuse();
      this.keys.push(m.id);
      for (const c of m.copies) this.copies.push({ key: m.id, ...c });
      this.all({ type: "keys-changed" });
    } else if (m.type === "share") {
      for (const c of m.copies) if (!this.copies.some((x) => x.key === c.key && x.device === c.device)) this.copies.push(c);
      this.all({ type: "keys-changed" });
    } else if (m.type === "older") {
      link.push({ type: "older", items: this.ready ? this.messages.filter((x) => x.slot === link.slot && !x.key).slice(0, 10).map((x) => ({ id: x.id, text: x.text })) : [] });
    } else if (m.type === "seal") {
      if (m.items.some((i) => !this.keys.includes(i.key) || !this.covers(i.key))) return refuse();
      for (const item of m.items) Object.assign(this.messages.find((x) => x.id === item.id), { key: item.key, data: item.data, sealed: true, text: undefined });
      link.push({ type: "sealed" });
    } else if (m.type === "send") {
      if (m.data ? !this.keys.includes(m.key) || !this.covers(m.key) : this.ready) return refuse();
      const saved = { id: this.messages.length + 1, slot: link.slot, ...m };
      this.messages.push(saved);
      for (const l of this.links) l.push({ type: "message", message: this.show(saved, l.slot) });
    }
  }
  // One phone: its own store, its own page.
  phone(slot, { store = memory(), browserCan = true } = {}) {
    const server = this;
    class Link {
      constructor() {
        this.readyState = 0;
        this.slot = slot;
        this.told = false;
        setTimeout(() => {
          this.readyState = 1;
          server.links.add(this);
          this.push({ type: "history", initial: true, messages: server.messages.map((m) => server.show(m, slot)),
                      has_more: false, lastRead: null, unread: 0, partner: slot === 1 ? "Ada" : "Tola" });
          this.onopen();
        });
      }
      push(m) { setTimeout(() => this.onmessage && this.readyState === 1 && this.onmessage({ data: JSON.stringify(m) })); }
      send(data) { server.take(this, JSON.parse(data)); }
      close() { this.readyState = 3; server.links.delete(this); }
    }
    const keys = browserCan ? createKeyRing({ crypto, store, space: "s1", user: `mark-${slot}`, send: (m) => chat.hand(m) }) : null;
    const chat = createChatClient({ url: "ws://test/", keys, WebSocketImpl: Link, newRequestId: () => webcrypto.randomUUID(),
                                    schedule: (fn) => setTimeout(fn, 1) });
    chat.connect();
    return { chat, store, keys, texts: () => chat.state.items.map((i) => i.text) };
  }
  sawAny(...words) { return words.some((w) => this.log.join("\n").includes(w)); }
}

test("two phones read each other's messages, and the server never sees a word", async () => {
  const server = new Server();
  const ada = server.phone(1);
  const tola = server.phone(2);
  await settle();
  ada.chat.send("is this the safe place now");
  await settle();
  tola.chat.startReply(1);
  tola.chat.send("tell me about the rice 🍚");
  await settle();
  const said = ["is this the safe place now", "tell me about the rice 🍚"];
  assert.deepEqual(ada.texts(), said);
  assert.deepEqual(tola.texts(), said);
  assert.equal(ada.chat.state.items[1].replyTo.preview, said[0]);
  assert.equal(server.sawAny("safe place", "rice"), false);
  assert.equal(server.messages.every((m) => m.data && !m.text), true);
  assert.equal(ada.chat.state.lock.on, true);
});

test("until the other person has opened the app, it works the older way, then their own older ones are locked", async () => {
  const server = new Server();
  const ada = server.phone(1);
  await settle();
  ada.chat.send("before you came");
  await settle();
  assert.equal(server.messages[0].text, "before you came");
  assert.equal(ada.chat.state.lock.on, false);
  const tola = server.phone(2);
  await settle();
  assert.deepEqual(tola.texts(), ["before you came"]);
  assert.equal(server.messages[0].key, undefined, "not locked before a backup could bring it back");
  await ada.chat.backUp(await crypto.fromPassword("a-long-passphrase-1", "mark-1", 10));
  await settle();
  assert.equal(Boolean(server.messages[0].key), true);
  assert.equal(server.messages[0].text, undefined);
  const again = server.phone(2, { store: tola.store });
  await settle();
  assert.deepEqual(again.texts(), ["before you came"]);
});

test("a new phone carries on at once, and older messages come back when the other person is there", async () => {
  const server = new Server();
  const ada = server.phone(1);
  const tola = server.phone(2);
  await settle();
  ada.chat.send("there was a note");
  await settle();
  ada.chat.disconnect();
  tola.chat.disconnect();
  server.links.clear();
  const newPhone = server.phone(2);
  await settle();
  assert.match(newPhone.texts()[0], /^Waiting for this message. It opens once Tola opens Me & You\.$/);
  assert.equal(newPhone.chat.state.lock.waiting, true);
  newPhone.chat.send("new phone o, it's me");
  await settle();
  assert.equal(newPhone.texts()[1], "new phone o, it's me");
  assert.equal(server.sawAny("it's me"), false);
  const adaBack = server.phone(1, { store: ada.store });
  await settle();
  assert.deepEqual(adaBack.texts(), ["there was a note", "new phone o, it's me"]);
  assert.deepEqual(newPhone.texts(), ["there was a note", "new phone o, it's me"]);
  assert.deepEqual(adaBack.chat.state.lock.newPhones.map((p) => p.mine), [false]);
});

test("after signing in with the password, a new phone opens everything by itself", async () => {
  const server = new Server();
  const ada = server.phone(1);
  await ada.store.set("password|mark-1", await crypto.fromPassword("a-long-passphrase-1", "mark-1", 10));
  const tola = server.phone(2);
  await settle();
  tola.chat.send("it said share");
  await settle();
  for (const p of [ada, tola]) p.chat.disconnect();
  server.links.clear();
  const store = memory();
  await store.set("password|mark-1", await crypto.fromPassword("a-long-passphrase-1", "mark-1", 10));
  const newPhone = server.phone(1, { store });
  await settle();
  assert.deepEqual(newPhone.texts(), ["it said share"]);
  assert.equal(newPhone.chat.state.lock.backedUp, true);
  assert.equal(store.kept.has("password|mark-1"), false, "the password's key isn't kept once used");
});

test("a changed password makes a new backup, and the other person's phone fills it", async () => {
  const server = new Server();
  const ada = server.phone(1);
  await ada.store.set("password|mark-1", await crypto.fromPassword("the-old-one-1", "mark-1", 10));
  const tola = server.phone(2);
  await settle();
  tola.chat.send("with ME");
  await settle();
  const old = server.devices.find((d) => d.kind === "backup").id;
  ada.chat.disconnect();
  const store = memory();
  await store.set("password|mark-1", await crypto.fromPassword("the-new-one-2", "mark-1", 10));
  const newPhone = server.phone(1, { store });
  await settle();
  assert.deepEqual(newPhone.texts(), ["with ME"]);
  const backup = server.devices.find((d) => d.kind === "backup");
  assert.notEqual(backup.id, old);
  assert.equal(server.copies.some((c) => c.device === backup.id), true);
});

test("a message moved, swapped or changed by the server doesn't open", async () => {
  const server = new Server();
  const ada = server.phone(1);
  const tola = server.phone(2);
  await settle();
  ada.chat.send("yes");
  tola.chat.send("no");
  await settle();
  const [first, second] = [1, 2].map((slot) => server.messages.find((m) => m.slot === slot)); // Either may land first.
  [first.data, second.data] = [second.data, first.data];
  const again = server.phone(2, { store: tola.store });
  await settle();
  assert.deepEqual(again.texts(), ["This message can't be shown.", "This message can't be shown."]);
  [first.data, second.data] = [second.data, first.data];
  first.slot = 2; // Passed off as Tola's.
  const third = server.phone(2, { store: tola.store });
  await settle();
  assert.equal(third.texts()[server.messages.indexOf(first)], "This message can't be shown.");
});

test("once locked, a chat never goes back, even if the server says nobody can open it", async () => {
  const server = new Server();
  const ada = server.phone(1);
  const tola = server.phone(2);
  await settle();
  tola.chat.disconnect();
  server.devices = server.devices.filter((d) => d.slot === 1);
  Object.defineProperty(server, "ready", { get: () => false });
  const again = server.phone(1, { store: ada.store });
  await settle();
  again.chat.send("still private");
  await settle();
  assert.equal(server.sawAny("still private"), false);
});

test("a browser that can't do it says so, and never shows nonsense", async () => {
  const server = new Server();
  const ada = server.phone(1);
  server.phone(2);
  await settle();
  ada.chat.send("hello");
  await settle();
  const old = server.phone(2, { browserCan: false });
  await settle();
  assert.deepEqual(old.texts(), ["This browser can't open encrypted messages. Try another one."]);
});

test("messages typed before the keys arrive wait, and go in order", async () => {
  const server = new Server();
  server.phone(2);
  await settle();
  const ada = server.phone(1);
  for (const t of ["one", "two", "three"]) ada.chat.send(t);
  await settle();
  assert.deepEqual(ada.texts(), ["one", "two", "three"]);
  assert.equal(ada.chat.state.items.every((i) => !i.pending), true);
  assert.equal(server.messages.every((m) => m.data), true);
});

test("your own words can be saved as a file from the phone", async () => {
  const server = new Server();
  const ada = server.phone(1);
  const tola = server.phone(2);
  await settle();
  ada.chat.send("mine");
  tola.chat.send("theirs");
  await settle();
  assert.deepEqual((await ada.chat.yours()).map((m) => m.text), ["mine"]);
});

test("the sign-in form waits for the password's key, then goes once", async () => {
  const store = memory();
  const listeners = [];
  let sent = 0;
  const form = {
    addEventListener: (_, fn) => listeners.push(fn),
    requestSubmit: () => {
      const event = { defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
      listeners.forEach((fn) => fn(event));
      if (!event.defaultPrevented) sent++;
    },
  };
  const quick = { ...crypto, fromPassword: (p, m) => crypto.fromPassword(p, m, 10) };
  watchPasswordForm(form, { emailField: { value: " Ada@Example.com " }, passwordField: { value: "a-long-passphrase-1" }, crypto: quick, store });
  form.requestSubmit();
  form.requestSubmit(); // A second tap.
  assert.equal(sent, 0);
  await settle();
  assert.equal(sent, 1);
  assert.equal(store.kept.has(`password|${await crypto.markOf("ada@example.com")}`), true);
});

test("the account's mark is the one the server works out", async () => {
  // chat.keys.mark("ada@example.com"), checked there too (chat/tests/test_keys.py).
  assert.equal(await crypto.markOf(" Ada@Example.com"), "tq6CAHFRjGTcMk4Fms7kmm86BzqhjhkGZ4emP+W1LLg=");
});
