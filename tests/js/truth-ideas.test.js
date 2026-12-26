// Two Truths' writing screen: load three, swap one, type over one.
const test = require("node:test");
const assert = require("node:assert/strict");
const { screen, draw } = require("../../static/js/own-pace.js");

class Node {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.on = {}; this.className = ""; this.textContent = ""; this.value = ""; this.disabled = false; this.type = ""; this.maxLength = 0; this.rows = 0; this.placeholder = ""; }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(k, f) { (this.on[k] ||= []).push(f); }
  append(...kids) { this.children.push(...kids); }
  get childNodes() { return this.children; }
  fire(k, event = {}) { (this.on[k] || []).forEach((f) => f(event)); }
  all() { return [this, ...this.children.flatMap((c) => (c instanceof Node ? c.all() : []))]; }
}
const doc = { createElement: (tag) => new Node(tag) };
const IDEAS = ["a", "b", "c", "d", "e", "f", "g"].map((x) => `I've done ${x}`);

function page(ideas = IDEAS) {
  const sent = [];
  const state = { screen: "write", phase: "playing", written: 0, number: 1, rounds: 3, my_score: 0, partner_score: 0, max_chars: 100 };
  const nodes = draw(doc, screen("two_truths", state, { partner: "Ben" }, {}), { act: (...x) => sent.push(x), win: { truthIdeas: ideas } }).flatMap((n) => n.all());
  const by = (cls) => nodes.filter((n) => n.className.split(" ").includes(cls));
  return { sent, three: by("own-load")[0], boxes: nodes.filter((n) => n.tag === "textarea"), swaps: by("own-swap"), lies: by("own-lie"),
    send: nodes.find((n) => n.textContent === "Send to Ben") };
}
const type = (box, value) => { box.value = value; box.fire("input"); };

test("one press fills all three with different lines, and the lie is theirs to mark", () => {
  const p = page();
  p.three.fire("click");
  assert.equal(new Set(p.boxes.map((b) => b.value)).size, 3);
  assert.ok(p.boxes.every((b) => IDEAS.includes(b.value)));
  assert.equal(p.send.disabled, true);
  p.lies[1].fire("click");
  assert.equal(p.send.disabled, false);
  p.send.fire("click");
  assert.deepEqual(p.sent, [["write", { round: 0, lines: p.boxes.map((b) => b.value), lie: 1 }]]);
});

test("what they typed or changed stays when they load again", () => {
  const p = page();
  type(p.boxes[0], "I own two cats");
  p.three.fire("click");
  assert.equal(p.boxes[0].value, "I own two cats");
  type(p.boxes[1], `${p.boxes[1].value} twice`);
  const kept = p.boxes[1].value, third = p.boxes[2].value;
  p.three.fire("click");
  assert.equal(p.boxes[1].value, kept);
  assert.notEqual(p.boxes[2].value, third);
});

test("swapping a line unmarks it as the lie, and swapping never runs out", () => {
  const p = page();
  p.three.fire("click");
  p.lies[0].fire("click");
  for (let i = 0; i < 30; i++) {
    const before = p.boxes[0].value;
    p.swaps[0].fire("click");
    assert.notEqual(p.boxes[0].value, before);
    assert.equal(new Set(p.boxes.map((b) => b.value)).size, 3);
  }
  assert.equal(p.lies[0].attrs["aria-pressed"], "false");
  assert.equal(p.send.disabled, true);
});

test("without a list it's the three empty boxes, as before", () => {
  const p = page([]);
  assert.equal(p.three, undefined);
  assert.equal(p.swaps.length, 0);
  p.boxes.forEach((b, i) => type(b, ` line\n${i} `));
  p.lies[2].fire("click");
  p.send.fire("click");
  assert.deepEqual(p.sent[0][1].lines, ["line 0", "line 1", "line 2"]);
});
