const { test } = require("node:test");
const assert = require("node:assert");
const { look } = require("../../static/js/waiting.js");
const { keep } = require("../../static/js/invite-send.js");

function page({ here = false, state = "visible", active = null } = {}) {
  const went = [];
  return { went, document: { visibilityState: state, activeElement: active }, location: { assign: (to) => went.push(to) },
    fetch: async () => ({ ok: true, json: async () => ({ here }) }) };
}

test("opens the space once they've joined, and not before", async () => {
  const no = page();
  assert.equal(await look(no, "/api/", "/s/1/"), false);
  assert.deepEqual(no.went, []);
  const yes = page({ here: true });
  assert.equal(await look(yes, "/api/", "/s/1/"), true);
  assert.deepEqual(yes.went, ["/s/1/"]);
});

test("never while the page is hidden or something is being typed", async () => {
  assert.equal(await look(page({ here: true, state: "hidden" }), "", ""), false);
  assert.equal(await look(page({ here: true, active: { matches: () => true, value: "https://" } }), "", ""), false);
});

test("the link stays on this device until another one replaces it", () => {
  const kept = {};
  const store = { getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = v; }, removeItem: (k) => { delete kept[k]; } };
  assert.equal(keep(store, "a", ""), null);
  assert.equal(keep(store, "a", "https://x/invite/#1").url, "https://x/invite/#1");
  assert.equal(keep(store, "a", "").url, "https://x/invite/#1"); // Back from WhatsApp.
  assert.equal(keep(store, "b", ""), null); // Cancelled or replaced since.
  assert.equal(keep(store, "a", ""), null);
});
