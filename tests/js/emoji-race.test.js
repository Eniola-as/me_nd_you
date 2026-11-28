// What the Emoji Decoder panel shows, and when a stale guess is resent.
const test = require("node:test");
const assert = require("node:assert/strict");
const { panel, resendStale } = require("../../static/js/emoji-race.js");

const current = { key: "e:1", emoji: "🦁👑", category: "Movies", difficulty: "easy" };
const guessing = {
  phase: "guessing", round: 1, number: 3, total: 10, current, points: 2, hint_cost: 1, my_score: 4,
  partner_score: 2, tries_left: 3, gave_up: false, hint: null, my_guesses: [], partner_tries_left: 3,
  partner_gave_up: false, outcome: null, results: null,
};

test("while guessing: the emoji, tries, the hint and its cost, no answer", () => {
  const view = panel(guessing, "Ben");
  assert.equal(view.emoji, "🦁👑");
  assert.equal(view.banner, "Round 1 · Puzzle 3 of 10 · You 4 · Ben 2");
  assert.equal(view.kind, "Movies · Easy · 2 points");
  assert.equal(view.triesLeft, "3 tries left");
  assert.equal(view.partnerStatus, "Ben: 3 tries left");
  assert.equal(view.hintButton, "Hint (costs 1 point)");
  assert.equal(view.form, true);
  assert.equal(view.giveUp, true);
  assert.equal(view.outcome, "");
  assert.equal(panel({ ...guessing, round: 2, hint_cost: 2 }, "Ben").hintButton, "Hint (costs 2 points)");
});

test("the hint once asked for, and no second hint button", () => {
  const view = panel({ ...guessing, hint: "Disney classic" }, "Ben");
  assert.equal(view.hint, "Disney classic");
  assert.equal(view.hintButton, null);
});

test("out of tries or given up: no box, waiting on the other player", () => {
  assert.deepEqual([panel({ ...guessing, tries_left: 0 }, "Ben").form, panel({ ...guessing, tries_left: 0 }, "Ben").triesLeft],
    [false, "You're out of tries."]);
  const gave = panel({ ...guessing, gave_up: true, partner_tries_left: 1 }, "Ben");
  assert.deepEqual([gave.form, gave.giveUp, gave.triesLeft, gave.partnerStatus],
    [false, false, "You gave up on this one.", "Ben: 1 try left"]);
  assert.equal(panel({ ...guessing, partner_gave_up: true }, "Ben").partnerStatus, "Ben gave up.");
});

test("when it's over: who got it and the answer, then Next", () => {
  const over = { ...guessing, phase: "over" };
  assert.equal(panel({ ...over, outcome: { winner: "you", answer: "The Lion King", points: 2 } }, "Ben").outcome,
    "You got it: The Lion King (+2)");
  assert.equal(panel({ ...over, outcome: { winner: "partner", answer: "The Lion King", points: 1 } }, "Ben").outcome,
    "Ben got it: The Lion King (+1)");
  const nobody = panel({ ...over, outcome: { winner: null, answer: "The Lion King", points: 0 } }, "Ben");
  assert.deepEqual([nobody.outcome, nobody.next, nobody.form], ["Nobody got it. It was: The Lion King", true, false]);
});

test("the end of the round: every puzzle, the winner and a rematch", () => {
  const finished = { phase: "finished", round: 1, current: null, my_score: 9, partner_score: 12,
    results: [{ emoji: "🦁👑", answer: "The Lion King", winner: "partner", points: 2 },
      { emoji: "🌧️🐱🐶", answer: "Raining cats and dogs", winner: null, points: 0 }] };
  const view = panel(finished, "Ben");
  assert.deepEqual(view.results, ["🦁👑 The Lion King: Ben (+2)", "🌧️🐱🐶 Raining cats and dogs: Nobody"]);
  assert.equal(view.winner, "Ben wins!");
  assert.equal(view.rematch, true);
  assert.equal(panel({ ...finished, my_score: 12 }, "Ben").winner, "It's a draw!");
  assert.equal(panel({ ...finished, my_score: 13 }, "Ben").winner, "You win!");
});

test("a stale guess is sent again only for the same puzzle still being guessed", () => {
  const pending = { card: "e:1", stale: true };
  assert.equal(resendStale(pending, guessing), true);
  assert.equal(resendStale({ ...pending, stale: false }, guessing), false);
  assert.equal(resendStale(pending, { ...guessing, phase: "over" }), false);
  assert.equal(resendStale(pending, { ...guessing, current: { ...current, key: "e:2" } }), false);
  assert.equal(resendStale(null, guessing), false);
});
