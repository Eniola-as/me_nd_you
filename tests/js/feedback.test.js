// Tap feedback (owner, 2026-11-27): a 10 ms tick on every tap and a 25 ms
// pulse at key moments, on phones that support vibration, unless this
// device has Vibration turned off in Settings (on by default).
const test = require("node:test");
const assert = require("node:assert/strict");
const { TICK, PULSE, isEnabled, setEnabled, vibrate, isTappable, pulseOnChange } = require("../../static/js/feedback.js");

function memoryStorage(initial = {}) {
  const data = { ...initial };
  return {
    getItem: (key) => (key in data ? data[key] : null),
    setItem: (key, value) => { data[key] = String(value); },
    data,
  };
}
const brokenStorage = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };

function phone() {
  const calls = [];
  return { calls, vibrate: (ms) => { calls.push(ms); return true; } };
}

test("the durations", () => {
  assert.equal(TICK, 10);
  assert.equal(PULSE, 25);
});

test("on by default, and off once turned off on this device", () => {
  const storage = memoryStorage();
  assert.equal(isEnabled(storage), true);
  setEnabled(storage, false);
  assert.equal(isEnabled(storage), false);
  setEnabled(storage, true);
  assert.equal(isEnabled(storage), true);
});

test("blocked storage never breaks anything and counts as on", () => {
  assert.equal(isEnabled(brokenStorage), true);
  assert.doesNotThrow(() => setEnabled(brokenStorage, false));
});

test("vibrates only when supported and switched on", () => {
  const nav = phone();
  assert.equal(vibrate(nav, memoryStorage(), TICK), true);
  assert.deepEqual(nav.calls, [10]);
  assert.equal(vibrate(nav, memoryStorage({ "meyou-vibration": "off" }), PULSE), false);
  assert.deepEqual(nav.calls, [10]);
  assert.equal(vibrate({}, memoryStorage(), TICK), false); // iPhone Safari: no vibrate().
  assert.equal(vibrate(undefined, memoryStorage(), TICK), false);
});

test("a vibrate() that throws is ignored", () => {
  const nav = { vibrate() { throw new Error("not allowed"); } };
  assert.equal(vibrate(nav, memoryStorage(), TICK), false);
});

test("a key moment pulses when it happens while you watch, never on loading the page", () => {
  let pulses = 0;
  const changed = pulseOnChange(() => { pulses += 1; });
  changed("answers:q1", "revealed", "revealed"); // Already revealed when the page loaded.
  assert.equal(pulses, 0);
  changed("answers:q2", "answering", "revealed");
  changed("answers:q2", "answering", "revealed");
  assert.equal(pulses, 0);
  changed("answers:q2", "revealed", "revealed"); // It happens now.
  assert.equal(pulses, 1);
  changed("answers:q2", "revealed", "revealed"); // Later updates of the same card.
  assert.equal(pulses, 1);
  changed("done:d1", null, "confirmed");
  changed("done:d1", "claimed", "confirmed");
  assert.equal(pulses, 1);
  changed("done:d1", "confirmed", "confirmed");
  assert.equal(pulses, 2);
});

test("taps on buttons, links styled as buttons, mode tiles and the card tick; disabled ones don't", () => {
  const el = (tag, { classes = [], disabled = false } = {}) => ({
    tagName: tag.toUpperCase(),
    disabled,
    classList: { contains: (name) => classes.includes(name) },
    getAttribute: (name) => (name === "aria-disabled" && disabled ? "true" : null),
  });
  assert.equal(isTappable(el("button")), true);
  assert.equal(isTappable(el("a", { classes: ["button"] })), true);
  assert.equal(isTappable(el("a", { classes: ["mode-card"] })), true);
  assert.equal(isTappable(el("button", { classes: ["flip-container"] })), true);
  assert.equal(isTappable(el("button", { disabled: true })), false);
  assert.equal(isTappable(el("a", { classes: ["mode-card"], disabled: true })), false);
  assert.equal(isTappable(el("a")), false);
  assert.equal(isTappable(el("p")), false);
  assert.equal(isTappable(null), false);
});
