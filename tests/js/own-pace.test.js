const test = require("node:test");
const assert = require("node:assert/strict");
const { screen } = require("../../static/js/own-pace.js");
const { fromState } = require("../../static/js/result-card.js");

const names = { partner: "Ben" };
const wave = { total: 10, score: 2, max_chars: 60, partner_answered: 3 };
const view = (state) => screen("wavelength", { ...wave, ...state }, names);

test("Same Wavelength: a prompt, a match, a close one and the wait", () => {
  const answer = view({ screen: "answer", current: { prompt: 3, text: "Name a Lagos street food" } });
  assert.equal(answer.where, "Prompt 4 of 10");
  assert.deepEqual(answer.form.act("Suya"), ["answer", { prompt: 3, text: "Suya" }]);
  const c = { prompt: 3, text: "Q", my_answer: "Suya", partner_answer: "suya", verdict: "match", matched: true, my_vote: null };
  assert.equal(view({ screen: "reveal", current: c }).title, "Same wavelength!");
  const close = view({ screen: "reveal", current: { ...c, verdict: "close", matched: null } });
  assert.deepEqual(close.two.map((b) => b.act[1].count), [true, false]);
  assert.equal(close.buttons.length, 0);
  const voted = view({ screen: "reveal", current: { ...c, verdict: "close", matched: null, my_vote: true } });
  assert.equal(voted.two, null);
  assert.deepEqual(voted.buttons[0].act, ["next", { prompt: 3 }]);
  assert.match(view({ screen: "waiting" }).parts[0].p, /Ben's turn/);
});

test("Same Wavelength: the other already said no: it is settled, so Next is enough", () => {
  const c = { prompt: 1, text: "Q", my_answer: "a", partner_answer: "ab", verdict: "close", matched: false, my_vote: null };
  assert.deepEqual(view({ screen: "reveal", current: c }).buttons[0].act, ["next", { prompt: 1 }]);
});

test("Two Truths: write, guess, reveal; the lie is only shown at the reveal", () => {
  const base = { number: 1, rounds: 3, my_score: 1, partner_score: 0, max_chars: 100 };
  const t = (state, page) => screen("two_truths", { ...base, ...state }, names, page);
  assert.equal(t({ screen: "write", written: 0 }).write.round, 0);
  const guess = t({ screen: "guess", current: { round: 0, lines: ["A", "", "C"] } });
  assert.equal(guess.picks[1].text, "Hidden");
  assert.deepEqual(guess.pickAct(2), ["guess", { round: 0, pick: 2 }]);
  const reveal = t({ screen: "reveal", current: { round: 0, lines: ["A", "B", "C"], lie: 1, pick: 1, caught: true } });
  assert.deepEqual(reveal.rows.map((r) => r.who), ["True", "The lie", "True"]);
  const waiting = { phase: "playing", screen: "waiting", can_write_ahead: true, written: 1 };
  assert.equal(t(waiting).buttons[0].label, "Write my next three now");
  assert.equal(t(waiting, { writeAhead: true, round: 1 }).write.round, 1);
  // Theirs came in meanwhile: the form stays until this round is sent.
  assert.equal(t({ ...waiting, screen: "guess", current: { round: 0, lines: ["a", "b", "c"] } }, { writeAhead: true, round: 1 }).write.round, 1);
  assert.ok(t({ ...waiting, written: 2, screen: "guess", current: { round: 0, lines: ["a", "b", "c"] } }, { writeAhead: true, round: 1 }).picks);
});

test("the result card holds a score and a title, never a name", () => {
  const card = fromState({ style: "team", team_total: 84, team_score: 20 }, "Who Knows Who Best", true, { title: "Mind Readers" });
  assert.deepEqual(card, { game: "Who Knows Who Best", score: "84", of: "points, together", line: "Mind Readers" });
  assert.equal(fromState({ style: "race", totals: { mine: 30, partner: 28 } }, "Emoji Decoder", true, null).score, "30 : 28");
  assert.equal(fromState({ style: "team", team_total: 0 }, "Emoji Decoder", true, null), null);
});

test("Ayo: my pits, their pits, the last move and the end", () => {
  const s = { pits: [4, 4, 4, 4, 4, 4, 0, 3, 4, 4, 4, 4], my_score: 2, partner_score: 0, playable: [0, 2], news: null,
    last: { by_you: false, pit: 6, path: [7, 8, 9, 10], taken: [], gain: 0 } };
  const play = screen("ayo", { ...s, screen: "play" }, names);
  assert.equal(play.title, "Your move");
  assert.deepEqual(play.board.act(2), ["sow", { pit: 2 }]);
  assert.match(play.parts[0].p, /Ben sowed 4 seeds\./);
  assert.equal(screen("ayo", { ...s, screen: "waiting", playable: [] }, names).title, "Ben's move");
  assert.equal(screen("ayo", { ...s, screen: "end", winner: "partner" }, names).title, "Ben wins!");
});
