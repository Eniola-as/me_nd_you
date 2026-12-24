// End-to-end encryption for the chat (owner, 2026-12-24: "do like
// WhatsApp"): nothing to set up and no codes. This phone makes its own key
// pair and keeps the private half; the server only passes on public halves
// and keys that are already locked (chat/keys.py).
//
// - A chat key (AES-GCM, 256 bits) locks the messages. Every device of both
//   people has its own copy, locked with a secret only that device and the
//   one that made the copy can work out (ECDH P-256, then HKDF).
// - A phone that has a chat key makes the copies a new phone lacks, by
//   itself, so older messages come back there.
// - Someone's backup is one more device. Its private half is stored on the
//   server, locked with a key worked out from their password (PBKDF2), so a
//   new phone can open it straight after signing in.
// - Every message is tied to its chat, its writer and its own id: moved or
//   swapped, it doesn't open.
(function (root) {
  const CURVE = { name: "ECDH", namedCurve: "P-256" };
  const PASSWORD_ROUNDS = 600000;
  const COPIES_AT_ONCE = 20;
  const utf8 = new TextEncoder();

  const toText = (bytes) => {
    let s = "";
    for (const b of new Uint8Array(bytes)) s += String.fromCharCode(b);
    return btoa(s);
  };
  const toBytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
  const join = (...parts) => {
    const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let at = 0;
    for (const p of parts) {
      out.set(p, at);
      at += p.length;
    }
    return out;
  };

  function createCrypto(webcrypto) {
    const { subtle } = webcrypto;
    const random = (n) => webcrypto.getRandomValues(new Uint8Array(n));

    async function lock(key, bytes, label) {
      const iv = random(12);
      const out = await subtle.encrypt({ name: "AES-GCM", iv, additionalData: utf8.encode(label) }, key, bytes);
      return join(iv, new Uint8Array(out));
    }
    async function open(key, packed, label) {
      const out = await subtle.decrypt(
        { name: "AES-GCM", iv: packed.slice(0, 12), additionalData: utf8.encode(label) }, key, packed.slice(12));
      return new Uint8Array(out);
    }
    const aes = (raw) => subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);

    async function between(privateKey, publicText, salt, label) {
      const other = await subtle.importKey("raw", toBytes(publicText), CURVE, false, []);
      const secret = await subtle.deriveBits({ name: "ECDH", public: other }, privateKey, 256);
      const base = await subtle.importKey("raw", secret, "HKDF", false, ["deriveKey"]);
      return subtle.deriveKey({ name: "HKDF", hash: "SHA-256", salt, info: utf8.encode(label) }, base,
        { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
    }

    return {
      newId: () => webcrypto.randomUUID ? webcrypto.randomUUID()
        : "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) => (c ^ (random(1)[0] & (15 >> (c / 4)))).toString(16)),
      newChatKey: () => random(32),

      // A device's key pair. `extractable` only for a backup's.
      async newPair(extractable = false) {
        const pair = await subtle.generateKey(CURVE, extractable, ["deriveBits"]);
        return { privateKey: pair.privateKey, public: toText(await subtle.exportKey("raw", pair.publicKey)) };
      },

      // A chat key's copy for one device.
      async copyFor(device, me, chatKey, label) {
        const salt = random(16);
        const where = `me-you chat key|${label}|${device.id}`;
        const key = await between(me.privateKey, device.public, salt, where);
        return toText(join(salt, await lock(key, chatKey, where)));
      },
      async openCopy(copy, device, privateKey, label) {
        const packed = toBytes(copy.data);
        const where = `me-you chat key|${label}|${device}`;
        const key = await between(privateKey, copy.from, packed.slice(0, 16), where);
        return open(key, packed.slice(16), where);
      },

      async lockText(chatKey, text, label) {
        return toText(await lock(await aes(chatKey), utf8.encode(text), `me-you message|${label}`));
      },
      async openText(chatKey, data, label) {
        return new TextDecoder().decode(await open(await aes(chatKey), toBytes(data), `me-you message|${label}`));
      },

      // The key made from a password. `mark` is that account's own salt,
      // worked out from its email address (markOf).
      async fromPassword(password, mark, rounds = PASSWORD_ROUNDS) {
        const base = await subtle.importKey("raw", utf8.encode(password.normalize("NFKC")), "PBKDF2", false, ["deriveKey"]);
        return subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt: utf8.encode(mark), iterations: rounds }, base,
          { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
      },
      async markOf(email) {
        const bytes = await subtle.digest("SHA-256", utf8.encode(`me-you chat backup|${email.trim().toLowerCase()}`));
        return toText(bytes);
      },
      async lockPrivate(privateKey, passwordKey, id) {
        const raw = new Uint8Array(await subtle.exportKey("pkcs8", privateKey));
        return toText(await lock(passwordKey, raw, `me-you backup|${id}`));
      },
      async openPrivate(secret, passwordKey, id) {
        const raw = await open(passwordKey, toBytes(secret), `me-you backup|${id}`);
        return subtle.importKey("pkcs8", raw, CURVE, false, ["deriveBits"]);
      },
    };
  }

  // What this phone remembers: its own key pair, the chat keys, and that a
  // chat is locked. In IndexedDB, which can hold a private key that not
  // even this page can read out.
  function createStore(indexedDB) {
    let db = null;
    const opened = () => (db = db || new Promise((done, fail) => {
      const request = indexedDB.open("me-you-keys", 1);
      request.onupgradeneeded = () => request.result.createObjectStore("keys");
      request.onsuccess = () => done(request.result);
      request.onerror = () => fail(request.error);
      request.onblocked = () => fail(new Error("blocked"));
    }));
    const run = async (mode, act) => {
      const store = (await opened()).transaction("keys", mode).objectStore("keys");
      return new Promise((done, fail) => {
        const request = act(store);
        store.transaction.oncomplete = () => done(request.result);
        store.transaction.onabort = store.transaction.onerror = () => fail(store.transaction.error || request.error);
      });
    };
    return {
      get: (name) => run("readonly", (s) => s.get(name)),
      set: (name, value) => run("readwrite", (s) => s.put(value, name)),
      remove: (name) => run("readwrite", (s) => s.delete(name)),
    };
  }

  // One chat's keys on this phone. `user` is this account's mark (markOf).
  function createKeyRing({ crypto, store, space, user, send }) {
    let me = null; // { id, public, privateKey }
    let shown = null; // The server's last word on devices and copies.
    let chatKeys = {}; // id -> bytes
    let trusted = new Set(); // Keys fit for sending: made by a device in this chat.
    let locked = false; // This chat is end-to-end encrypted, for good.
    let backedUp = false;
    let sentCopies = new Set(); // Handed over, not yet confirmed.

    const spot = (name) => `${name}|${user}|${space}`;
    const label = (key) => `${space}|${key}`;
    const messageLabel = (key, by, ref) => `${space}|${key}|${by}|${ref}`;

    async function start() {
      me = await store.get(`device|${user}`);
      if (!me) {
        me = { id: crypto.newId(), ...(await crypto.newPair()) };
        await store.set(`device|${user}`, me);
        me = (await store.get(`device|${user}`)) || me; // Another tab may have been first.
      }
      const kept = await store.get(spot("chat"));
      if (kept) {
        chatKeys = kept.chatKeys;
        trusted = new Set(kept.trusted);
        locked = kept.locked;
      }
    }
    const hello = () => ({ type: "device", id: me.id, public: me.public });
    const keep = () => store.set(spot("chat"), { chatKeys, trusted: [...trusted], locked });

    async function take(message) {
      shown = message;
      const known = new Set(message.devices.map((d) => d.public));
      let changed = false;
      const openAll = async (device, privateKey) => {
        for (const copy of message.copies) {
          if (copy.device !== device) continue;
          if (!chatKeys[copy.key]) {
            try {
              chatKeys[copy.key] = await crypto.openCopy(copy, device, privateKey, label(copy.key));
              changed = true;
            } catch (e) {
              continue; // Not one we can open; another device may still share it.
            }
          }
          if (known.has(copy.from) && !trusted.has(copy.key)) {
            trusted.add(copy.key);
            changed = true;
          }
        }
      };
      await openAll(me.id, me.privateKey);
      const passwordKey = await store.get(`password|${user}`);
      if (passwordKey) {
        let opened = null;
        if (message.backup) {
          try {
            opened = await crypto.openPrivate(message.backup.secret, passwordKey, message.backup.id);
          } catch (e) {
            opened = null; // Locked with an earlier password.
          }
        }
        if (opened) await openAll(message.backup.id, opened);
        else await makeBackup(passwordKey);
        await store.remove(`password|${user}`);
      }
      backedUp = Boolean(message.backup) || backedUp;
      if (message.ready && !locked) {
        locked = true;
        changed = true;
      }
      if (changed) await keep();
      await shareMissing();
    }

    async function makeBackup(passwordKey) {
      const pair = await crypto.newPair(true);
      const id = crypto.newId();
      send({ type: "backup", id, public: pair.public, secret: await crypto.lockPrivate(pair.privateKey, passwordKey, id) });
      backedUp = true;
    }

    // The copies other devices lack, of every key this phone has.
    async function shareMissing() {
      const copies = [];
      for (const key of shown.keys) {
        if (!chatKeys[key.id]) continue;
        for (const device of shown.devices) {
          const name = `${key.id}|${device.id}`;
          if (key.has.includes(device.id) || sentCopies.has(name)) continue;
          sentCopies.add(name);
          copies.push({ key: key.id, device: device.id, from: me.public,
                        data: await crypto.copyFor(device, me, chatKeys[key.id], label(key.id)) });
        }
      }
      for (let i = 0; i < copies.length; i += COPIES_AT_ONCE) {
        send({ type: "share", copies: copies.slice(i, i + COPIES_AT_ONCE) });
      }
    }

    // The newest key everyone has, or a new one.
    async function keyToUse() {
      const everyone = shown.devices;
      const found = [...shown.keys].reverse().find((k) => chatKeys[k.id] && trusted.has(k.id));
      if (found) return found.id;
      const id = crypto.newId();
      const chatKey = crypto.newChatKey();
      const copies = [];
      for (const device of everyone) {
        copies.push({ device: device.id, from: me.public, data: await crypto.copyFor(device, me, chatKey, label(id)) });
      }
      chatKeys[id] = chatKey;
      trusted.add(id);
      await keep();
      shown.keys.push({ id, has: everyone.map((d) => d.id) });
      send({ type: "key", id, copies });
      return id;
    }

    async function lockMessage(text, ref) {
      const key = await keyToUse();
      return { key, data: await crypto.lockText(chatKeys[key], text, messageLabel(key, shown.you, ref)) };
    }

    // The text; null if this phone doesn't have the key (yet), false if it
    // has and the message still doesn't open (damaged or moved).
    async function openMessage({ key, data, by, ref }) {
      if (!chatKeys[key]) return null;
      try {
        return await crypto.openText(chatKeys[key], data, messageLabel(key, by, ref));
      } catch (e) {
        return false;
      }
    }

    return {
      start,
      hello,
      take,
      lockMessage,
      openMessage,
      keyMissing: () => { sentCopies = new Set(); }, // The server says a copy is missing: make it again.
      async passwordGiven(passwordKey) {
        await store.set(`password|${user}`, passwordKey);
      },
      get you() { return shown && shown.you; },
      get known() { return Boolean(shown); },
      get locked() { return locked; },
      get backedUp() { return backedUp; },
      // Someone's backup has the keys, so losing every phone loses nothing.
      get safe() { return Boolean(shown && shown.devices.some((d) => d.kind === "backup")); },
      get waiting() { return Boolean(shown) && shown.keys.some((k) => !chatKeys[k.id]); },
      // When each person's later phones came: the first one isn't news.
      get newPhones() {
        const seen = { true: false, false: false };
        return (shown ? shown.devices : []).filter((d) => d.kind === "phone").filter((d) => {
          const first = !seen[d.mine];
          seen[d.mine] = true;
          return !first;
        }).map((d) => ({ mine: d.mine, at: d.addedAt }));
      },
    };
  }

  // On the pages with a password box: before the form goes, keep the key
  // made from the password on this phone, so the chat can open or make the
  // backup once signed in. Never in the way: any trouble, or more than a
  // few seconds, and the form just goes.
  function watchPasswordForm(form, { emailField, passwordField, crypto, store, wait = 4000 }) {
    let done = false;
    let busy = false;
    form.addEventListener("submit", (event) => {
      if (done || event.defaultPrevented) return;
      event.preventDefault();
      if (busy) return;
      busy = true;
      const submitter = event.submitter;
      const work = (async () => {
        const mark = await crypto.markOf(emailField.value);
        await store.set(`password|${mark}`, await crypto.fromPassword(passwordField.value, mark));
      })().catch(() => {});
      Promise.race([work, new Promise((r) => setTimeout(r, wait))]).then(() => {
        done = true;
        form.requestSubmit(submitter);
      });
    });
  }

  function here(window) {
    const webcrypto = window.crypto;
    if (!webcrypto || !webcrypto.subtle || !window.indexedDB) return null;
    return { crypto: createCrypto(webcrypto), store: createStore(window.indexedDB) };
  }

  // <script data-form="..." data-email="..." data-password="..."> on a page
  // with a password box: ids of the form and its two boxes.
  if (root.document && root.document.currentScript && root.document.currentScript.dataset.password) {
    const { email, password } = root.document.currentScript.dataset;
    root.document.addEventListener("DOMContentLoaded", () => {
      const tools = here(root);
      const emailField = root.document.getElementById(email);
      const passwordField = root.document.getElementById(password);
      if (tools && emailField && passwordField) watchPasswordForm(passwordField.form, { emailField, passwordField, ...tools });
    });
  }

  const api = { createCrypto, createStore, createKeyRing, watchPasswordForm, here };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.meYouKeys = api;
})(typeof self !== "undefined" ? self : this);
