// What the Who Knows Who Best panel shows (static/js/who-knows.js): the
// shared start, end and shelf screens with this game's words, About me's
// spotlight, Predict and Rank It both at once, the reveal, and building a
// submission from taps. The server decides everything; nothing here ever
// holds the other player's picks before the reveal.
const test = require("node:test");
const assert = require("node:assert/strict");
const { panel, facing, rankTap, payloadFor, sideBySide } = require("../../static/js/who-knows.js");

const names = { partner: "Ben" };
const options = [{ id: 0, text: "Jollof" }, { id: 1, text: "Suya" }, { id: 2, text: "Pepper soup" }];
const current = { key: "w:1", text: "Go-to order at a buka?", category: "Food", difficulty: "medium", points: 2,
  options, subject: "partner", role: "guesser" };
const base = {
  style: "team", styles: ["race", "team"], default_style: "team", style_by: null, style_notice: null,
  phase: "answering", round: 1, rounds: 3, round_type: "about", round_name: "About me", number: 3, total: 10,
  current, mine: null, partner_done: false, outcome: null, previous: null, results: null, game_over: false,
  stars: null, news: null, round_winner: null, game_winner: null, new_best: null, rounds_played: [],
  team_score: 6, team_total: 6,
};
const race = { ...base, style: "race", my_score: 4, partner_score: 2, totals: { mine: 4, partner: 2 } };

test("each phase has its own screen", () => {
  assert.deepEqual(["choosing", "answering", "reveal"].map((phase) => panel({ ...base, phase }, names).screen),
    ["choose", "game", "reveal"]);
  assert.equal(panel({ ...base, phase: "round_over" }, names).screen, "round_end");
  assert.equal(panel({ ...base, phase: "round_over", game_over: true }, names).screen, "game_end");
});

test("the start screen: Team up picked by default, in this game's words, with its shelf", () => {
  const view = panel({ ...base, phase: "choosing", current: null }, names, null, { solved: 12, title: "Getting Warmer",
    next: 50, next_title: "Mind Readers", badges: ["Perfect round"], best: 18, race: null });
  assert.deepEqual(view.start.styles.map((s) => [s.label, s.selected]), [["Race", false], ["Team up", true]]);
  assert.match(view.start.styles[1].about, /Every right guess adds up/);
  assert.match(view.start.styles[0].about, /whoever guessed/);
  assert.equal(view.shelf.lines[0], "🏆 Getting Warmer · 12 questions solved");
  assert.equal(panel({ ...base, phase: "choosing" }, names, null, { solved: 1 }).shelf.lines[0], "1 question solved");
});

test("the bar: where you are, the round's name and the score", () => {
  assert.equal(panel(base, names, 18).bar, "Round 1 of 3 · About me · 3/10 · Team score: 6 · Best 18");
  assert.equal(panel(base, names, 18).scores, "Team score: 6"); // Not "Team 6": that reads like a name.
  assert.equal(panel(race, names).scores, "You 4 · Ben 2");
});

test("About me, guessing: whose question it is and one row of options", () => {
  const view = panel(base, names);
  assert.equal(view.spotlight, "This one's about Ben");
  assert.equal(view.question.text, "Go-to order at a buka?");
  assert.equal(view.question.kind, "Food · Medium · 2 points");
  assert.deepEqual(view.steps.map((s) => [s.name, s.label]), [["guess", "What would Ben pick?"]]);
  assert.deepEqual(view.steps[0].options, options);
  assert.equal(view.rank, false);
});

test("About me, in the spotlight: your own answer", () => {
  const view = panel({ ...base, current: { ...current, subject: "you", role: "subject" } }, names);
  assert.equal(view.spotlight, "This one's about you");
  assert.deepEqual(view.steps.map((s) => [s.name, s.label]), [["answer", "Your answer. Ben guesses it."]]);
});

test("Predict: your answer and your guess, sent together", () => {
  const view = panel({ ...base, round_type: "predict", round_name: "Predict My Answer",
    current: { ...current, subject: null, role: "both" } }, names);
  assert.equal(view.spotlight, "");
  assert.deepEqual(view.steps.map((s) => [s.name, s.label]), [["answer", "Your answer"],
    ["prediction", "What would Ben pick?"]]);
});

test("Rank It: your order and theirs, tapped in order", () => {
  const four = [...options, { id: 3, text: "Moi moi" }];
  const view = panel({ ...base, round_type: "rank", current: { ...current, options: four, subject: null, role: "both" } },
    names);
  assert.equal(view.rank, true);
  assert.deepEqual(view.steps.map((s) => [s.name, s.label]), [["order", "Your order: tap them 1st to 4th"],
    ["prediction", "Ben's order, as you think: tap them 1st to 4th"]]);
});

test("once you've sent it: waiting, your picks shown back, nothing of theirs", () => {
  const sent = panel({ ...base, mine: { guess: 1 } }, names);
  assert.equal(sent.waiting, "Sent. Waiting for Ben…");
  assert.equal(sent.sent, true);
  assert.deepEqual(sent.picks, { guess: 1 });
  const theirs = panel({ ...base, partner_done: true }, names);
  assert.equal(theirs.waiting, "Ben has answered.");
  assert.equal(theirs.sent, false);
});

test("the last reveal stays on the next question for whoever wasn't there", () => {
  const previous = { key: "w:9", text: "Dream holiday?", round: "about", my_points: 0, partner_points: 2,
    team_points: 2 };
  assert.equal(panel({ ...base, previous }, names).previous, "Last one: Dream holiday? · Team +2");
  assert.equal(panel({ ...race, previous }, names).previous, "Last one: Dream holiday? · You +0 · Ben +2");
  assert.equal(panel(base, names).previous, "");
});

test("the About me reveal: the answer, the guess and who scored", () => {
  const outcome = { key: "w:1", text: "Go-to order at a buka?", round: "about", options, subject: "partner",
    answer: 0, guess: 0, right: true, my_points: 2, partner_points: 0, team_points: 2 };
  const view = panel({ ...base, phase: "reveal", outcome }, names);
  assert.equal(view.reveal.title, "Go-to order at a buka?");
  assert.deepEqual(view.reveal.cards, [
    { heading: "Ben's answer", rows: [{ text: "Jollof" }], note: "You guessed Jollof", right: true,
      guess: { who: "You guessed", text: "Jollof" } },
  ]);
  // On the page: the guess and the answer, side by side.
  assert.deepEqual(sideBySide(view.reveal.cards), [
    { heading: "You guessed", rows: [{ text: "Jollof" }], right: true, note: "Right" },
    { heading: "Ben's answer", rows: [{ text: "Jollof" }], right: null, note: "" },
  ]);
  assert.equal(view.reveal.total, "Team +2");
  const missed = panel({ ...race, phase: "reveal", outcome: { ...outcome, subject: "you", guess: 2, right: false,
    my_points: 0, partner_points: 0 } }, names);
  assert.deepEqual(missed.reveal.cards, [
    { heading: "Your answer", rows: [{ text: "Jollof" }], note: "Ben guessed Pepper soup", right: false,
      guess: { who: "Ben guessed", text: "Pepper soup" } },
  ]);
  assert.equal(missed.reveal.total, "You +0 · Ben +0");
  assert.equal(view.reveal.next, "Next");
});

test("the Predict reveal shows all four answers", () => {
  const outcome = { key: "w:2", text: "₦10 million?", round: "predict", options, my_answer: 0, partner_answer: 1,
    my_prediction: 1, partner_prediction: 2, my_right: true, partner_right: false, my_points: 3, partner_points: 0,
    team_points: 3 };
  const reveal = panel({ ...race, phase: "reveal", outcome }, names).reveal;
  assert.deepEqual(reveal.cards, [
    { heading: "Ben's answer", rows: [{ text: "Suya" }], note: "You guessed Suya", right: true },
    { heading: "Your answer", rows: [{ text: "Jollof" }], note: "Ben guessed Pepper soup", right: false },
  ]);
  assert.equal(reveal.total, "You +3 · Ben +0");
});

test("the Rank It reveal: both orders and both guesses, and Spot on", () => {
  const four = [{ id: 2, text: "C" }, { id: 0, text: "A" }, { id: 3, text: "D" }, { id: 1, text: "B" }];
  const outcome = { key: "w:3", text: "Rank these", round: "rank", options: four, my_order: [0, 1, 2, 3],
    partner_order: [3, 2, 1, 0], my_prediction: [3, 2, 1, 0], partner_prediction: [1, 0, 2, 3], my_right: true,
    partner_right: false, my_exact: true, partner_exact: false, my_points: 2, partner_points: 0, team_points: 2 };
  // One card per order, listed down the page; each place marked against the guess.
  const reveal = panel({ ...base, phase: "reveal", outcome }, names).reveal;
  assert.deepEqual(reveal.cards, [
    { heading: "Ben's order", note: "You guessed it exactly. Spot on!", right: true, rows: [
      { text: "1. D", right: true }, { text: "2. C", right: true },
      { text: "3. B", right: true }, { text: "4. A", right: true }] },
    { heading: "Your order", note: "Ben got 2 of 4 in the right place", right: false, rows: [
      { text: "1. A", right: false, miss: "Ben said B" }, { text: "2. B", right: false, miss: "Ben said A" },
      { text: "3. C", right: true }, { text: "4. D", right: true }] },
  ]);
  assert.equal(reveal.total, "Team +2");
});

test("a round's end lists every question with its points", () => {
  const results = [{ text: "Q1?", my_points: 2, partner_points: 0, team_points: 2 },
    { text: "Q2?", my_points: 0, partner_points: 0, team_points: 0 }];
  const team = panel({ ...base, phase: "round_over", results, team_score: 2, stars: { round: 1 } }, names);
  assert.deepEqual(team.end.results, ["Q1? +2", "Q2? –"]);
  assert.equal(team.end.title, "Round 1 of 3 done");
  assert.equal(team.end.button.action, "next_round");
  const raced = panel({ ...race, phase: "round_over", results, round_winner: "you", stars: { round: 2 } }, names);
  assert.deepEqual(raced.end.results, ["Q1? you +2 · Ben +0", "Q2? you +0 · Ben +0"]);
  assert.equal(raced.end.winner, "You win round 1!");
});

test("rank taps: in order, a second tap takes one out", () => {
  assert.deepEqual(rankTap([], 2), [2]);
  assert.deepEqual(rankTap([2], 0), [2, 0]);
  assert.deepEqual(rankTap([2, 0, 3], 0), [2, 3]);
});

test("a submission is sent only once every step is complete", () => {
  const steps = [{ name: "answer" }, { name: "prediction" }];
  assert.equal(payloadFor(steps, { answer: 1 }, false), null);
  assert.deepEqual(payloadFor(steps, { answer: 1, prediction: 0 }, false), { answer: 1, prediction: 0 });
  const ranks = [{ name: "order" }, { name: "prediction" }];
  assert.equal(payloadFor(ranks, { order: [0, 1, 2], prediction: [0, 1, 2, 3] }, true, 4), null);
  assert.deepEqual(payloadFor(ranks, { order: [3, 1, 2, 0], prediction: [0, 1, 2, 3] }, true, 4),
    { order: [3, 1, 2, 0], prediction: [0, 1, 2, 3] });
  assert.equal(payloadFor([{ name: "guess" }], {}, false), null);
});

// Questions from saved Daily answers (CP6): typed, then settled by the person it's about.
const dailyCurrent = { key: "wd:4", text: "What's your dream holiday?", category: "Daily Question", difficulty: "medium",
  points: 2, options: [], subject: "partner", role: "guesser", daily: true, date: "3 Nov" };

test("a Daily-answer question, guessing: the day it's from and one box to type in", () => {
  const view = panel({ ...base, current: dailyCurrent }, names);
  assert.equal(view.question.kind, "Daily Question · 3 Nov · 2 points");
  // The guesser sees the question as it was asked, quoted (owner, 2026-12-13).
  assert.equal(view.question.text, "Ben was asked: “What's your dream holiday?”");
  assert.equal(view.spotlight, "This one's about Ben");
  assert.deepEqual(view.steps, [{ name: "text", kind: "text", label: "What did Ben answer?", options: [] }]);
  assert.equal(view.waiting, "");
});

test("a Daily-answer question about you: nothing to send, the other guesses", () => {
  const view = panel({ ...base, current: { ...dailyCurrent, subject: "you", role: "subject" } }, names);
  assert.equal(view.question.text, "What's your dream holiday?"); // Yours stays as it is.
  assert.deepEqual(view.steps, []);
  assert.equal(view.waiting, "Ben is guessing what you answered.");
});

test("a typed guess is sent trimmed, and never empty", () => {
  const steps = [{ name: "text", kind: "text" }];
  assert.equal(payloadFor(steps, {}, false), null);
  assert.equal(payloadFor(steps, { text: "   " }, false), null);
  assert.deepEqual(payloadFor(steps, { text: "  A beach " }, false), { text: "A beach" });
});

test("waiting for Got it: both see the answer and the guess; only the person it's about is asked", () => {
  const judging = { answer_text: "A quiet beach", guess_text: "Somewhere warm", can_judge: false };
  const guessing = panel({ ...base, phase: "judging", current: dailyCurrent, judging }, names);
  assert.equal(guessing.screen, "reveal");
  assert.deepEqual(guessing.reveal.cards, [
    { heading: "Ben's answer", rows: [{ text: "A quiet beach" }], note: "You guessed “Somewhere warm”", right: null,
      guess: { who: "You guessed", text: "Somewhere warm" } },
  ]);
  assert.equal(sideBySide(guessing.reveal.cards)[0].note, ""); // Nobody has said yet.
  assert.equal(guessing.reveal.total, "");
  assert.equal(guessing.judge, null);
  assert.equal(guessing.reveal.waiting, "Waiting for Ben to say if you got it…");
  const theirs = panel({ ...base, phase: "judging", current: { ...dailyCurrent, subject: "you", role: "subject" },
    judging: { ...judging, can_judge: true } }, names);
  assert.equal(theirs.reveal.cards[0].heading, "Your answer");
  assert.equal(theirs.reveal.cards[0].note, "Ben guessed “Somewhere warm”");
  assert.deepEqual(theirs.judge, { ask: "Did Ben get it?", yes: "Got it", no: "Not quite" });
  assert.equal(theirs.reveal.waiting, "");
});

test("the Daily-answer reveal: the answer, the guess and whether it counted", () => {
  const outcome = { key: "wd:4", text: "What's your dream holiday?", round: "about", options: [], subject: "partner",
    answer: null, guess: null, right: true, daily: true, date: "3 Nov", matched: true,
    answer_text: "A quiet beach", guess_text: "a quiet beach!", my_points: 2, partner_points: 0, team_points: 2 };
  const reveal = panel({ ...base, phase: "reveal", current: dailyCurrent, outcome }, names).reveal;
  assert.deepEqual(reveal.cards, [
    { heading: "Ben's answer", rows: [{ text: "A quiet beach" }], note: "You guessed “a quiet beach!”", right: true,
      guess: { who: "You guessed", text: "a quiet beach!" } },
  ]);
  assert.equal(reveal.total, "Team +2");
  assert.equal(reveal.next, "Next");
});

test("the last question and the round's list say what was answered, for whoever wasn't there", () => {
  const about = { text: "Go-to order?", round: "about", options, subject: "partner", answer: 0, guess: 2, my_points: 0,
    partner_points: 0, team_points: 0 };
  assert.equal(panel({ ...base, previous: about }, names).previous,
    "Last one: Go-to order? Ben said Jollof, you guessed Pepper soup. Team +0");
  const predict = { text: "Best snack?", round: "predict", options, my_answer: 1, partner_answer: 0, my_points: 1,
    partner_points: 0, team_points: 1 };
  const end = panel({ ...base, phase: "round_over", results: [predict], team_score: 1, stars: { round: 1 } }, names).end;
  assert.deepEqual(end.results, ["Best snack? Ben said Jollof, you said Suya. +1"]);
});

test("once you've sent yours, the page faces the next question and says you can carry on", () => {
  const next = { ...current, key: "w:2", text: "Best Sunday food?" };
  const state = { ...base, mine: { guess: 1 }, ahead: { number: 5, current: next } };
  const view = panel(state, names);
  assert.equal(view.sent, false);
  assert.equal(view.question.text, "Best Sunday food?");
  assert.match(view.where, /5\/10$/);
  assert.equal(view.waiting, "Sent. Carry on while Ben catches up, or come back later.");
  assert.equal(facing(state).current.key, "w:2");
  assert.equal(facing({ ...state, phase: "reveal" }).current.key, state.current.key);
});
