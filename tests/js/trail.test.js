// Where people get stuck (owner, 2026-12-24): buttons by their own names,
// dead taps, errors in our scripts, and dropped games. Never any text.
const test = require("node:test");
const assert = require("node:assert/strict");
const { createTrail, nameOf } = require("../../static/js/trail.js");

function make() {
  const sent = [];
  const clock = { now: 1000 };
  return { sent, clock, trail: createTrail({ send: (b) => sent.push(b), page: () => "/settings/", now: () => clock.now }) };
}
const el = (over) => ({ dataset: {}, id: "", tagName: "BUTTON", className: "", closest: () => null,
  getAttribute(name) { return this[name] || null; }, textContent: "what someone wrote", ...over });

test("a button goes by its own name, never its text", () => {
  assert.equal(nameOf(el({ id: "next-btn" })), "next-btn");
  assert.equal(nameOf(el({ dataset: { step: "send" }, id: "x" })), "send");
  assert.equal(nameOf(el({ closest: () => el({ action: "/s/9f2c-11/custom-questions/" }) })), "custom questions");
  assert.equal(nameOf(el({ className: "chip on" })), "chip");
  assert.equal(nameOf(el({})), "");
});

test("a link never carries an invitation's secret", () => {
  assert.equal(nameOf(el({ tagName: "A", href: "/invite/aB3xSecretToken_99/accept/?x=hello" })), "open invite accept");
  assert.equal(nameOf(el({ tagName: "A", href: "/s/0b1c/moments/#note-4" })), "open moments");
});

test("taps wait and go together, with how long ago", () => {
  const { trail, sent, clock } = make();
  trail.tap("a");
  clock.now += 500;
  trail.tap("b");
  assert.equal(sent.length, 0);
  trail.flush();
  assert.deepEqual(sent[0].steps, [{ k: "tap", w: "a", ago: 500 }, { k: "tap", w: "b", ago: 0 }]);
  trail.flush();
  assert.equal(sent.length, 1);
});

test("three quick taps that change nothing are noted once", () => {
  const { trail, sent, clock } = make();
  const checks = [0, 200, 400].map((ms) => { clock.now = 1000 + ms; return trail.tap("save"); });
  checks.forEach((check) => check());
  assert.deepEqual(sent.flatMap((b) => b.steps).filter((s) => s.k === "taps").map((s) => s.w), ["save"]);
});

test("not when the page answered, or the taps were slow", () => {
  const { trail, sent, clock } = make();
  const a = [trail.tap("save"), trail.tap("save"), trail.tap("save")];
  trail.changed();
  a.forEach((check) => check());
  for (let i = 0; i < 3; i++) { clock.now += 2000; trail.tap("next")(); }
  trail.flush();
  assert.equal(sent.flatMap((b) => b.steps).some((s) => s.k === "taps"), false);
});

test("an error keeps our file, line and kind, and no message", () => {
  const { trail, sent } = make();
  trail.error("https://x/static/js/play-seats.0123456789ab.js?v=1", 12, "TypeError");
  trail.error("https://x/s/secret/", 3, "Bad words here");
  assert.deepEqual(sent.map((b) => b.steps[0].w), ["play-seats.js:12 TypeError", "page:3 Error"]);
});

test("two drops in three minutes, not one", () => {
  const { trail, sent, clock } = make();
  trail.dropped();
  clock.now += 4 * 60 * 1000;
  trail.dropped();
  assert.equal(sent.length, 0);
  clock.now += 1000;
  trail.dropped();
  assert.equal(sent[0].steps[0].k, "lost");
});

test("one page can't send forever", () => {
  const { trail, sent } = make();
  for (let i = 0; i < 500; i++) trail.tap("x" + i);
  trail.flush();
  assert.equal(sent.flatMap((b) => b.steps).length, 200);
});
