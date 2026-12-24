const test = require("node:test");
const assert = require("node:assert/strict");
const howTo = require("../../static/js/how-to.js");

function memory() {
  const data = new Map();
  return { getItem: (k) => (data.has(k) ? data.get(k) : null), setItem: (k, v) => data.set(k, v) };
}

function page() {
  const listeners = {};
  const on = (name) => ({ addEventListener: (type, fn) => { listeners[`${name}:${type}`] = fn; } });
  const dialog = { ...on("dialog"), open: false, shown: 0, showModal() { this.open = true; this.shown += 1; },
    close() { this.open = false; listeners["dialog:close"](); } };
  const ok = on("ok");
  return { dialog, tapOk: () => listeners["ok:click"](), doc: { getElementById: (id) => (id === "guide-modal" ? dialog : ok) } };
}

test("the steps show the first time, once per game and device, and open again when asked", () => {
  const storage = memory();
  const first = page();
  const open = howTo.setUp(first.doc, "ayo", storage);
  assert.equal(first.dialog.shown, 1);
  assert.equal(howTo.seen(storage, "ayo"), false); // Not until it's been closed.
  first.tapOk();
  assert.equal(howTo.seen(storage, "ayo"), true);
  open();
  assert.equal(first.dialog.shown, 2);
  const second = page();
  howTo.setUp(second.doc, "ayo", storage);
  assert.equal(second.dialog.shown, 0);
  const other = page();
  howTo.setUp(other.doc, "wave", storage); // Each game its own.
  assert.equal(other.dialog.shown, 1);
});

test("blocked storage shows it again, and nothing breaks", () => {
  const blocked = { getItem() { throw new Error("no"); }, setItem() { throw new Error("no"); } };
  for (const storage of [blocked, null]) {
    const p = page();
    howTo.setUp(p.doc, "ayo", storage);
    assert.equal(p.dialog.shown, 1);
    assert.doesNotThrow(p.tapOk);
  }
});
