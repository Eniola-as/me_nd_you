const test = require("node:test");
const assert = require("node:assert/strict");
const { seats, next } = require("../../static/js/play-seats.js");
const lines = (kind, state) => { const s = seats(kind, state); return [s.you.line, s.you.tone, s.partner.line, s.partner.tone]; };

test("Questions: who has answered, never what", () => {
  const card = { current: { key: "q:1" }, phase: "answering" };
  assert.deepEqual(lines("question", card), ["Your turn to answer", "now", "Not yet", ""]);
  assert.deepEqual(lines("question", { ...card, partner_answered: true }), ["Your turn to answer", "now", "Has answered", "done"]);
  assert.deepEqual(lines("question", { ...card, my_answer: "x" }), ["Answered", "done", "Not yet", ""]);
  assert.deepEqual(lines("question", { ...card, phase: "revealed" }), ["Answered", "done", "Answered", "done"]);
});

test("Would You Rather: the same, with picks", () => {
  const card = { current: { key: "w:1" }, phase: "picking" };
  assert.deepEqual(lines("would", { ...card, partner_picked: true }), ["Your turn to pick", "now", "Has picked", "done"]);
});

test("Truth or Dare: whose turn, who is doing it, and who has to confirm", () => {
  assert.deepEqual(lines("turns", { current: null, your_turn: true }), ["Your turn", "now", "Waiting", ""]);
  const mine = { current: { key: "t:1", kind: "dare" }, drawn_by_you: true, your_turn: false };
  assert.deepEqual(lines("turns", mine), ["Doing it", "now", "Waiting", ""]);
  assert.deepEqual(lines("turns", { ...mine, current: { key: "t:2", kind: "truth" } }), ["Answering", "now", "Waiting", ""]);
  assert.deepEqual(lines("turns", { ...mine, done: "claimed" }), ["Waiting", "", "To confirm", "now"]);
  assert.deepEqual(lines("turns", { ...mine, done: "not_yet" }), ["Doing it", "now", "Waiting", ""]);
  assert.deepEqual(lines("turns", { ...mine, done: "confirmed" }), ["Waiting", "", "Their turn", "now"]);
  assert.deepEqual(lines("turns", { ...mine, response: { text: "x" }, your_turn: true }), ["Your turn", "now", "Waiting", ""]);
  assert.deepEqual(lines("turns", { ...mine, drawn_by_you: false, done: "claimed" }), ["To confirm", "now", "Waiting", ""]);
});

test("the guessing games show points", () => {
  assert.deepEqual(lines("points", { my_score: 1, partner_score: 4 }), ["1 point", "", "4 points", ""]);
});

test("Next is the main button only once the card is settled", () => {
  const card = { current: { key: "q:1" }, phase: "answering" };
  assert.deepEqual(next("question", card), { label: "Skip this card", main: false, restart: false });
  assert.deepEqual(next("question", { ...card, phase: "revealed" }), { label: "Next card", main: true, restart: false });
  assert.equal(next("turns", { current: { key: "t" }, response: { aloud: true } }).main, true);
  assert.equal(next("turns", { current: { key: "t" }, done: "claimed" }).main, false);
  assert.equal(next("question", { finished: true }).restart, true);
  const lastDare = { finished: true, current: { key: "t" }, drawn_by_you: true };
  assert.equal(next("turns", lastDare).restart, false); // Still to do.
  assert.equal(next("turns", { ...lastDare, done: "confirmed" }).restart, true);
});
