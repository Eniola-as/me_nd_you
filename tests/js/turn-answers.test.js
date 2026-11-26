// What the truth panel shows in Truth or Dare, and when moving on warns first.
const test = require("node:test");
const assert = require("node:assert/strict");
const { truthPanel, donePanel, moveOnWarning, turnLabel } = require("../../static/js/turn-answers.js");

const truth = { key: "t1", kind: "truth", text: "Question?" };
const dare = { key: "d1", kind: "dare", text: "Do it." };
const challenge = { key: "c1", mode: "challenge", kind: "", text: "Hold hands." };

test("no panel without a truth on screen", () => {
  assert.equal(truthPanel({ current: null }, "Ben").show, false);
  assert.equal(truthPanel({ current: dare, drawn_by_you: true }, "Ben").show, false);
});

test("your truth: the box and both buttons until you answer", () => {
  const panel = truthPanel({ current: truth, drawn_by_you: true, response: null }, "Ben");
  assert.deepEqual(panel, { show: true, form: true, answer: null, heading: "", status: "", canReact: false });
});

test("their truth: waiting, no box", () => {
  const panel = truthPanel({ current: truth, drawn_by_you: false, response: null }, "Ben");
  assert.equal(panel.form, false);
  assert.equal(panel.status, "Waiting for Ben to answer.");
});

test("a typed answer shows for both, with reactions", () => {
  const response = { text: "My answer", aloud: false };
  const mine = truthPanel({ current: truth, drawn_by_you: true, response: { ...response, by_you: true } }, "Ben");
  assert.deepEqual(mine, { show: true, form: false, answer: "My answer", heading: "Your answer", status: "", canReact: true });
  const theirs = truthPanel({ current: truth, drawn_by_you: false, response: { ...response, by_you: false } }, "Ben");
  assert.equal(theirs.heading, "Ben's answer");
  assert.equal(theirs.canReact, true);
});

test("said it out loud: no text and no reactions", () => {
  const mine = truthPanel({ current: truth, drawn_by_you: true, response: { text: null, aloud: true, by_you: true } }, "Ben");
  assert.deepEqual(mine, { show: true, form: false, answer: null, heading: "", status: "You said it out loud.", canReact: false });
  const theirs = truthPanel({ current: truth, drawn_by_you: false, response: { text: null, aloud: true, by_you: false } }, "Ben");
  assert.equal(theirs.status, "Ben said it out loud.");
});

test("drawing while the partner's truth is unanswered warns first", () => {
  assert.equal(moveOnWarning({ current: truth, drawn_by_you: false, response: null }, "Ben"),
    "Ben hasn't answered their truth yet. Move on anyway?");
});

test("no warning once answered, for your own card, or with no card", () => {
  assert.equal(moveOnWarning({ current: truth, drawn_by_you: false, response: { text: "x", aloud: false } }, "Ben"), null);
  assert.equal(moveOnWarning({ current: truth, drawn_by_you: true, response: null }, "Ben"), null);
  assert.equal(moveOnWarning({ current: dare, drawn_by_you: true, done: null }, "Ben"), null);
  assert.equal(moveOnWarning({ current: null }, "Ben"), null);
});

test("no Done panel for truths or without a card", () => {
  assert.equal(donePanel({ current: truth, drawn_by_you: true }, "Ben").show, false);
  assert.equal(donePanel({ current: null }, "Ben").show, false);
});

test("your dare or challenge: Done until the partner says yes", () => {
  const base = { show: true, done: true, confirm: false };
  assert.deepEqual(donePanel({ current: dare, drawn_by_you: true, done: null }, "Ben"), { ...base, status: "" });
  assert.deepEqual(donePanel({ current: challenge, drawn_by_you: true, done: "not_yet" }, "Ben"),
    { ...base, status: "Ben says not yet." });
  assert.deepEqual(donePanel({ current: dare, drawn_by_you: true, done: "claimed" }, "Ben"),
    { show: true, done: false, confirm: false, status: "Waiting for Ben to confirm." });
  assert.deepEqual(donePanel({ current: dare, drawn_by_you: true, done: "confirmed" }, "Ben"),
    { show: true, done: false, confirm: false, status: "Ben confirmed you did it." });
});

test("their dare or challenge: confirm once they tap Done", () => {
  const theirs = (done) => donePanel({ current: dare, drawn_by_you: false, done }, "Ben");
  assert.deepEqual(theirs(null), { show: true, done: false, confirm: false, status: "Waiting for Ben to do it." });
  assert.deepEqual(theirs("claimed"), { show: true, done: false, confirm: true, status: "Ben says they did it." });
  assert.equal(theirs("not_yet").status, "You said not yet. Waiting for Ben.");
  assert.equal(theirs("confirmed").status, "You confirmed it.");
});

test("Mixed: whose card it is, or nothing for a card for both", () => {
  assert.equal(turnLabel({ current: truth, type: "truth", drawn_by_you: true, for_both: false }, "Ben"), "Your truth");
  assert.equal(turnLabel({ current: dare, type: "dare", drawn_by_you: false, for_both: false }, "Ben"), "Ben's dare");
  assert.equal(turnLabel({ current: challenge, type: "challenge", drawn_by_you: false, for_both: false }, "Ben"),
    "Ben's challenge");
  assert.equal(turnLabel({ current: { key: "q1" }, type: "question", drawn_by_you: false, for_both: true }, "Ben"), null);
  assert.equal(turnLabel({ current: null, type: null, for_both: true }, "Ben"), null);
});

test("drawing while the partner's dare or challenge isn't confirmed warns first", () => {
  assert.equal(moveOnWarning({ current: dare, drawn_by_you: false, done: null }, "Ben"),
    "Ben hasn't finished their dare yet. Move on anyway?");
  assert.equal(moveOnWarning({ current: challenge, drawn_by_you: false, done: "not_yet" }, "Ben"),
    "Ben hasn't finished their challenge yet. Move on anyway?");
  assert.equal(moveOnWarning({ current: dare, drawn_by_you: false, done: "claimed" }, "Ben"),
    "Ben says they did it and is waiting for you to confirm. Move on anyway?");
  assert.equal(moveOnWarning({ current: dare, drawn_by_you: false, done: "confirmed" }, "Ben"), null);
});
