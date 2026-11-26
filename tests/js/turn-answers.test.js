// What the truth panel shows in Truth or Dare, and when moving on warns first.
const test = require("node:test");
const assert = require("node:assert/strict");
const { truthPanel, moveOnWarning } = require("../../static/js/turn-answers.js");

const truth = { key: "t1", kind: "truth", text: "Question?" };
const dare = { key: "d1", kind: "dare", text: "Do it." };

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

test("no warning once answered, for your own card, for dares, or with no card", () => {
  assert.equal(moveOnWarning({ current: truth, drawn_by_you: false, response: { text: "x", aloud: false } }, "Ben"), null);
  assert.equal(moveOnWarning({ current: truth, drawn_by_you: true, response: null }, "Ben"), null);
  assert.equal(moveOnWarning({ current: dare, drawn_by_you: false }, "Ben"), null);
  assert.equal(moveOnWarning({ current: null }, "Ben"), null);
});
