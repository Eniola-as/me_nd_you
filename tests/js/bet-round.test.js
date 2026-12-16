// The bet round on screen (owner, 2026-12-13; play.games.bet): round 3 of
// Who Knows Who Best and Emoji Decoder. "How sure?" with hearts (Just a
// guess 1, Pretty sure 2, I know this one 3, or none), the hearts left, both
// bets at the reveal, Emoji Decoder's 5-second look, and the best bet round
// kept apart from the best round. The server decides everything; nothing
// here ever holds the other player's bet before the reveal.
const test = require("node:test");
const assert = require("node:assert/strict");
const wk = require("../../static/js/who-knows.js");
const ed = require("../../static/js/emoji-decoder.js");
const screens = require("../../static/js/play-style-screens.js");

const names = { partner: "Ben" };
const labels = { 1: "Just a guess", 2: "Pretty sure", 3: "I know this one" };
const options = [{ id: 0, text: "Jollof" }, { id: 1, text: "Suya" }, { id: 2, text: "Pepper soup" }];
const wkBase = {
  style: "team", styles: ["race", "team"], default_style: "team", style_by: null, style_notice: null,
  phase: "answering", round: 3, rounds: 3, round_type: "predict", round_name: "Predict My Answer", number: 2,
  total: 10, current: { key: "w:1", text: "First move?", category: "Money", difficulty: "easy", points: 1, options,
    subject: null, role: "both" },
  mine: null, partner_done: false, outcome: null, previous: null, results: null, game_over: false, stars: null,
  news: null, round_winner: null, game_winner: null, new_best: null, rounds_played: [], team_score: 6, team_total: 46,
  bet_round: true, hearts_left: 2, hearts_most: 3, hearts_labels: labels,
};

test("Who Knows: round 3 asks How sure?, with only the hearts you have", () => {
  const view = wk.panel(wkBase, names);
  const step = view.steps.find((s) => s.name === "hearts");
  assert.equal(step.label, "How sure? ♥ 2 left");
  assert.equal(step.kind, "hearts");
  assert.deepEqual(step.options.map((o) => [o.id, o.text, Boolean(o.disabled)]), [
    [1, "♥ Just a guess", false], [2, "♥♥ Pretty sure", false], [3, "♥♥♥ I know this one", true]]);
  assert.match(view.bar, /♥ 2 left/);
});

test("Who Knows: no hearts picked is a bet of 0, and a pick goes with the answer", () => {
  const steps = wk.panel(wkBase, names).steps;
  assert.deepEqual(wk.payloadFor(steps, { answer: 0, prediction: 1 }, false), { answer: 0, prediction: 1 });
  assert.deepEqual(wk.payloadFor(steps, { answer: 0, prediction: 1, hearts: 2 }, false),
    { answer: 0, prediction: 1, hearts: 2 });
  assert.equal(wk.payloadFor(steps, { hearts: 2 }, false), null); // The answer and the guess still come first.
});

test("Who Knows: rounds 1 and 2 have no hearts", () => {
  const view = wk.panel({ ...wkBase, round: 2, round_type: "rank", bet_round: false, hearts_left: null }, names);
  assert.ok(!view.steps.some((s) => s.name === "hearts"));
  assert.doesNotMatch(view.bar, /♥/);
});

test("Who Knows: both bets at the reveal, with what each won or lost", () => {
  const outcome = { key: "w:1", text: "First move?", round: "predict", difficulty: "easy", options,
    my_points: 1, partner_points: 0, team_points: 1, my_answer: 0, partner_answer: 1, my_prediction: 1,
    partner_prediction: 2, my_right: true, partner_right: false, my_hearts: 3, partner_hearts: 1, my_change: 4,
    partner_change: -1 };
  const race = wk.panel({ ...wkBase, style: "race", phase: "reveal", outcome, my_score: 4, partner_score: 0 }, names);
  assert.equal(race.reveal.total, "You +4 (♥♥♥ on it) · Ben −1 (♥ on it)");
  const team = wk.panel({ ...wkBase, phase: "reveal", outcome }, names);
  assert.equal(team.reveal.total, "Team +3 · You ♥♥♥ · Ben ♥");
});

const edBase = {
  style: "race", styles: ["race", "team"], phase: "betting", round: 3, rounds: 3, number: 1, total: 10,
  current: { key: "e:1", emoji: "🦁👑", category: "Movies", difficulty: "medium", words: 3, points: 3 }, points: 3,
  final: false, hint_cost: 2, deadline: null, look_until: 105_000, seconds: 60, reveal_until: null,
  style_notice: null, ready: { mine: false, partner: false }, outcome: null, results: null, my_score: 0,
  partner_score: 0, totals: { mine: 10, partner: 8 }, streak: 0, partner_streak: 0, on_fire: false,
  partner_on_fire: false, guesses: [], tries_left: 3, gave_up: false, solved: null, hint: null,
  partner: { guessed: 0, hinted: false, solved: false, out: false, tries_left: 3 },
  bet_round: true, hearts_left: 10, hearts_most: 3, hearts_labels: labels, my_hearts: 0, my_bet: false,
  partner_bet: false, hearts_by: null,
};

test("Emoji Decoder: the look shows the emoji and How sure?, with no guess box", () => {
  const view = ed.panel(edBase, names);
  assert.equal(view.screen, "game");
  assert.equal(view.emoji, "🦁👑");
  assert.equal(view.guess, null);
  assert.equal(view.hintButton, "");
  assert.equal(view.giveUp, "");
  assert.equal(view.bet.ask, "How sure are you that you'll crack it? ♥ 10 left");
  assert.deepEqual(view.bet.options.map((o) => [o.hearts, o.text]), [
    [0, "No hearts"], [1, "♥ Just a guess"], [2, "♥♥ Pretty sure"], [3, "♥♥♥ I know this one"]]);
  assert.equal(view.bet.status, "");
});

test("Emoji Decoder: Race, once you've picked you wait; the other's bet is only that they picked", () => {
  const view = ed.panel({ ...edBase, my_bet: true, my_hearts: 2, partner_bet: true }, names);
  assert.equal(view.bet.locked, true);
  assert.equal(view.bet.picked, 2);
  assert.equal(view.bet.status, "Ben has picked too. Here comes the timer…");
  assert.equal(ed.panel({ ...edBase, my_bet: true, my_hearts: 2 }, names).bet.status, "You bet ♥♥. Waiting for Ben…");
});

test("Emoji Decoder: Team up, one shared bet and the last pick stands", () => {
  const team = { ...edBase, style: "team", team_score: 5, team_total: 30, tries_left: 5, hinted_by: null,
    partner_gave_up: false, my_hearts: 3, hearts_by: "partner", my_bet: false, partner_bet: true };
  const view = ed.panel(team, names);
  assert.equal(view.bet.locked, false);
  assert.equal(view.bet.picked, 3);
  assert.equal(view.bet.status, "Ben picked ♥♥♥ for you both. Change it if you like.");
});

test("Emoji Decoder: hearts you don't have can't be picked", () => {
  const view = ed.panel({ ...edBase, hearts_left: 1 }, names);
  assert.deepEqual(view.bet.options.map((o) => Boolean(o.disabled)), [false, false, true, true]);
});

test("Emoji Decoder: the look's end is the deadline the page nudges", () => {
  assert.equal(ed.nudgeAt(edBase), 105_000);
});

test("Emoji Decoder: the reveal adds the hearts", () => {
  const outcome = { answer: "The Lion King", timed_out: false, my_points: 3, partner_points: 2,
    solved: [{ who: "you", place: 1 }, { who: "partner", place: 2 }], my_hearts: 1, partner_hearts: 3,
    my_change: 4, partner_change: 5 };
  const view = ed.panel({ ...edBase, phase: "reveal", outcome }, names);
  assert.equal(view.reveal.hearts, "Hearts: you ♥ +1 · Ben ♥♥♥ +3");
  assert.ok(!view.reveal.lines.some((line) => line.includes("♥"))); // Those are drawn as emoji images.
  const missed = { answer: "x", timed_out: true, solved: [], my_points: 0, partner_points: 0, my_hearts: 2,
    partner_hearts: 0, my_change: -2, partner_change: 0 };
  assert.equal(ed.panel({ ...edBase, phase: "reveal", outcome: missed }, names).reveal.hearts,
    "Hearts: you ♥♥ −2 · Ben none");
  const team = { answer: "x", timed_out: false, solved_by: "you", team_points: 3, team_hearts: 2, team_change: 5 };
  assert.equal(ed.panel({ ...edBase, style: "team", phase: "reveal", outcome: team, team_score: 5 }, names)
    .reveal.hearts, "Hearts: ♥♥ +2");
  assert.equal(ed.panel({ ...edBase, round: 2, bet_round: false, phase: "reveal", outcome: { answer: "x", solved: [] } },
    names).reveal.hearts, undefined);
});

test("the shelf and the end keep the best bet round apart", () => {
  const shelf = screens.shelfView({ solved: 20, best: 24, best_bet: 31, badges: [] }, names);
  assert.ok(shelf.lines.includes("Team best: 24 · Best bet round: 31"));
  assert.equal(screens.shelfView({ solved: 0, best_bet: 5 }, names).empty, false);
  const end = screens.endView({ style: "team", round: 3, rounds: 3, game_over: true, team_score: 33,
    team_total: 70, new_best: true, bet_round: true, rounds_played: [{ team: 20 }, { team: 17 }, { team: 33 }] },
  names, 33);
  assert.equal(end.best, "New best bet round: 33!");
  const plain = screens.endView({ style: "team", round: 3, rounds: 3, game_over: true, team_score: 12,
    team_total: 60, new_best: false, bet_round: true, rounds_played: [{ team: 30 }, { team: 18 }, { team: 12 }] },
  names, 40);
  assert.equal(plain.best, "Bet round: 12 · Your best bet round: 40");
  const round = screens.endView({ style: "team", round: 3, rounds: 3, game_over: false, team_score: 12,
    new_best: false, bet_round: true }, names, 40);
  assert.equal(round.score, "Your best bet round: 40");
});

test("the best the page shows is the bet round's in round 3", () => {
  assert.equal(screens.bestFor({ bet_round: true }, { best_round: 24, best_bet_round: 31 }), 31);
  assert.equal(screens.bestFor({ bet_round: false }, { best_round: 24, best_bet_round: 31 }), 24);
  assert.equal(screens.bestFor({}, { best_round: 24 }), 24);
});
