// What the Emoji Decoder panel shows in Race and Team up, the server's
// timer as the page counts it, and when a stale guess is resent.
const test = require("node:test");
const assert = require("node:assert/strict");
const { panel, secondsLeft, clockOffset, resendStale, nudgeAt } = require("../../static/js/emoji-decoder.js");

const names = { partner: "Ben" };
const current = { key: "e:1", emoji: "🦁👑", category: "Movies", difficulty: "easy", words: 3, points: 2 };
const base = {
  style: "race", styles: ["race", "team"], phase: "guessing", round: 1, rounds: 3, number: 3, total: 10, current,
  points: 2, final: false, hint_cost: 1, deadline: 100_000, reveal_until: null, style_notice: null,
  ready: { mine: false, partner: false }, outcome: null, results: null,
};
const race = {
  ...base, my_score: 4, partner_score: 2, totals: { mine: 4, partner: 2 }, streak: 0, partner_streak: 0,
  on_fire: false, partner_on_fire: false, guesses: [], tries_left: 3, gave_up: false, solved: null, hint: null,
  partner: { guessed: 0, hinted: false, solved: false, out: false, tries_left: 3 },
};
const team = {
  ...base, style: "team", team_score: 7, team_total: 7, streak: 0, on_fire: false, guesses: [], tries_left: 5,
  hint: null, hinted_by: null, gave_up: false, partner_gave_up: false,
};

test("each state has its own screen", () => {
  assert.deepEqual(["choosing", "guessing", "reveal", "ready"].map((phase) => panel({ ...race, phase }, names).screen),
    ["choose", "game", "reveal", "ready"]);
});

test("the start screen: both styles, the chosen one marked, Race by default", () => {
  const view = panel({ ...race, phase: "choosing", current: null }, names);
  assert.equal(view.start.live, "Race is picked. Either of you can change it.");
  assert.deepEqual(view.start.styles.map((s) => [s.label, s.selected]), [["Race", true], ["Team up", false]]);
  assert.match(view.start.styles[1].about, /beat your best round/);
  const picked = panel({ ...team, phase: "choosing", current: null }, names);
  assert.deepEqual(picked.start.styles.map((s) => s.selected), [false, true]);
  assert.equal(panel({ ...team, phase: "choosing", style_notice: { style: "team" } }, names).notice,
    "Ben switched to Team up.");
});

test("a Race puzzle: the emoji, the word count, scores, tries and the hint's cost, no answer", () => {
  const view = panel(race, names);
  assert.equal(view.emoji, "🦁👑");
  assert.equal(view.kind, "Movies · Easy · 2 points · 3 words");
  assert.equal(view.bar, "Round 1 of 3 · 3/10 · You 4 · Ben 2");
  assert.deepEqual([view.where, view.scores], ["Round 1 of 3 · 3/10", "You 4 · Ben 2"]); // Two lines.
  assert.equal(view.guess.tries, "3 tries left");
  assert.equal(view.hintButton, "Hint (costs 1 point)");
  assert.equal(view.giveUp, "Give up");
  assert.equal(view.reveal, null);
  assert.equal(panel({ ...race, hint_cost: 2 }, names).hintButton, "Hint (costs 2 points)");
  assert.equal(panel({ ...race, current: { ...current, words: 1 } }, names).kind, "Movies · Easy · 2 points · 1 word");
});

test("the final puzzle is announced", () => {
  const view = panel({ ...race, final: true, points: 8, current: { ...current, difficulty: "hard" } }, names);
  assert.equal(view.final, "Final puzzle: double points!");
  assert.equal(view.kind, "Movies · Hard · 8 points · 3 words");
  assert.equal(panel(race, names).final, "");
});

test("Race: my guesses with So close!, and only what the partner did, never what", () => {
  const view = panel({
    ...race, tries_left: 2, guesses: [{ text: "lion queen", result: "wrong" }, { text: "lion kin", result: "close" }],
    partner: { guessed: 2, hinted: true, solved: false, out: false, tries_left: 1 },
  }, names);
  assert.deepEqual(view.guesses.map((g) => [g.text, g.mark]), [["lion queen", "✗"], ["lion kin", "So close!"]]);
  assert.equal(view.partnerStatus, "Ben guessed · used a hint");
  assert.equal(panel({ ...race, partner: { ...race.partner, hinted: true } }, names).partnerStatus, "Ben used a hint");
  assert.equal(panel({ ...race, partner: { ...race.partner, solved: true } }, names).partnerStatus, "Ben got it!");
  assert.equal(panel({ ...race, partner: { ...race.partner, out: true } }, names).partnerStatus,
    "Ben is out of this one.");
});

test("Race: done with a puzzle, the box goes and the other plays on", () => {
  const solved = panel({ ...race, solved: 1 }, names);
  assert.deepEqual([solved.guess, solved.giveUp, solved.hintButton], [null, "", ""]);
  assert.equal(solved.partnerStatus, "You got it! Waiting for Ben…");
  assert.equal(panel({ ...race, tries_left: 0 }, names).partnerStatus, "You're out of tries.");
  assert.equal(panel({ ...race, gave_up: true }, names).guess, null);
  assert.equal(panel({ ...race, hint: "Disney classic" }, names).hint, "Hint: Disney classic");
});

test("streaks: the fire from 3 in a row, for each player in Race", () => {
  assert.equal(panel({ ...race, streak: 3, on_fire: true }, names).streak, "🔥 3 in a row");
  assert.equal(panel({ ...race, partner_on_fire: true }, names).streak, "Ben 🔥");
  assert.equal(panel(race, names).streak, "");
});

test("a Team up puzzle: shared tries, both players' guesses, one hint, both must give up", () => {
  const view = panel({
    ...team, tries_left: 4, guesses: [{ by: "you", text: "lion", result: "wrong" },
      { by: "partner", text: "lion kin", result: "close" }], hint: "Disney", hinted_by: "partner",
  }, names);
  // "Team score: 7", not "Team 7", which reads like a team's name (owner, 2026-12-13).
  assert.equal(view.bar, "Round 1 of 3 · 3/10 · Team score: 7");
  assert.equal(panel(team, names, 24).bar, "Round 1 of 3 · 3/10 · Team score: 7 · Best 24");
  assert.deepEqual([panel(team, names, 24).scores, panel(team, names, 24).best], ["Team score: 7", "Best 24"]);
  assert.equal(panel(team, names).best, ""); // No best yet.
  assert.equal(view.guess.tries, "4 team tries left");
  assert.deepEqual(view.guesses.map((g) => [g.text, g.mark]), [["You: lion", "✗"], ["Ben: lion kin", "So close!"]]);
  assert.equal(view.hint, "Hint (Ben asked): Disney");
  assert.equal(view.hintButton, "");
  assert.equal(panel({ ...team, gave_up: true }, names).partnerStatus, "You want to give up. Waiting for Ben.");
  assert.equal(panel({ ...team, partner_gave_up: true }, names).partnerStatus,
    "Ben wants to give up. Tap Give up too to end it.");
  assert.equal(panel({ ...team, tries_left: 0 }, names).guess, null);
});

test("the reveal card: the answer, who got it and their points", () => {
  const raced = panel({
    ...race, phase: "reveal", outcome: { answer: "The Lion King", timed_out: false, my_points: 1, partner_points: 2,
      solved: [{ who: "partner", place: 1 }, { who: "you", place: 2 }] },
  }, names);
  assert.deepEqual(raced.reveal, { title: "The answer", answer: "The Lion King",
    lines: ["Ben got it first: +2", "You got it too: +1"], next: "Next" });
  const timedOut = panel({ ...race, phase: "reveal", ready: { mine: true, partner: false },
    outcome: { answer: "The Lion King", timed_out: true, my_points: 0, partner_points: 0, solved: [] } }, names);
  assert.deepEqual([timedOut.reveal.title, timedOut.reveal.lines, timedOut.reveal.next],
    ["Time's up!", ["Nobody got it."], "Waiting for Ben…"]);
  const teamed = panel({ ...team, phase: "reveal",
    outcome: { answer: "The Lion King", timed_out: false, team_points: 2, solved_by: "you" } }, names);
  assert.deepEqual(teamed.reveal.lines, ["You got it: team +2"]);
});

test("Ready?: no emoji, the last answer, and Start without them with a confirm", () => {
  const view = panel({ ...race, phase: "ready", current: null, deadline: null,
    previous: { emoji: "🦁👑", answer: "The Lion King" } }, names);
  assert.equal(view.emoji, "");
  assert.deepEqual(view.ready, { previous: "Last one: 🦁👑 The Lion King", mine: false, status: "",
    confirm: "Start without Ben? The timer starts now." });
  assert.equal(panel({ ...race, phase: "ready", current: null, ready: { mine: true, partner: false } }, names)
    .ready.status, "Waiting for Ben…");
  assert.equal(panel({ ...race, phase: "ready", current: null, ready: { mine: false, partner: true } }, names)
    .ready.status, "Ben is ready.");
});

test("a Race round's end, and the game's", () => {
  const over = { ...race, phase: "round_over", current: null, my_score: 9, partner_score: 4, round_winner: "you",
    game_over: false, results: [{ emoji: "🦁👑", answer: "The Lion King", my_points: 2, partner_points: 1 }] };
  const view = panel(over, names);
  assert.deepEqual([view.end.winner, view.end.score, view.end.celebrate, view.end.button.label],
    ["You win round 1!", "You 9 · Ben 4", "round_won", "Next round"]);
  assert.deepEqual(view.end.results, ["🦁👑 The Lion King: you +2 · Ben +1"]);
  assert.equal(panel({ ...over, round_winner: "tie" }, names).end.winner, "It's a tie!");
  assert.equal(view.screen, "round_end");
  const last = panel({ ...over, round: 3, game_over: true, game_winner: "tie", totals: { mine: 20, partner: 20 } },
    names);
  assert.deepEqual([last.screen, last.end.game, last.end.score, last.end.celebrate, last.end.button],
    ["game_end", "It's a tie!", "You 20 · Ben 20", "game_won", { action: "new_game", label: "Play again" }]);
  const lost = panel({ ...over, round: 3, game_over: true, game_winner: "partner", totals: { mine: 1, partner: 9 } },
    names);
  assert.deepEqual([lost.end.game, lost.end.score, lost.end.celebrate], ["Ben wins the game!", "You 1 · Ben 9", ""]);
});

test("a Team up round's end: a new best, and finishing the game together", () => {
  const over = { ...team, phase: "round_over", current: null, team_score: 12, new_best: true, results: [] };
  const view = panel(over, names, 12);
  assert.deepEqual([view.end.score, view.end.winner, view.end.celebrate], ["Round score: 12", "New best!", "new_best"]);
  assert.deepEqual([panel({ ...over, new_best: false }, names, 15).end.winner,
    panel({ ...over, new_best: false }, names, 15).end.score], ["Round score: 12", "Your best: 15"]);
  const last = panel({ ...over, round: 3, game_over: true, new_best: false, team_total: 30 }, names, 15);
  assert.deepEqual([last.end.game, last.end.score, last.end.celebrate],
    ["Well played, together!", "Game total: 30", "game_done"]);
});

test("the timer counts the server's time, whatever this page's clock says", () => {
  const offset = clockOffset(1_000_000, 999_000); // This page is a second behind.
  assert.equal(offset, 1000);
  assert.equal(secondsLeft(1_045_000, offset, 999_000), 45);
  assert.equal(secondsLeft(1_045_000, offset, 1_043_500), 1); // Rounds up: never shows 0 early.
  assert.equal(secondsLeft(1_045_000, offset, 1_044_000), 0);
  assert.equal(secondsLeft(1_045_000, offset, 2_000_000), 0);
  assert.equal(secondsLeft(null, offset, 0), null);
  assert.equal(clockOffset(undefined, 5), 0);
});

test("the page nudges the server at the puzzle's deadline, then the reveal's end", () => {
  assert.equal(nudgeAt(race), 100_000);
  assert.equal(nudgeAt({ ...race, phase: "reveal", reveal_until: 103_000 }), 103_000);
  assert.equal(nudgeAt({ ...race, phase: "ready" }), null);
  assert.equal(nudgeAt({ ...race, phase: "round_over" }), null);
  assert.equal(nudgeAt(null), null);
});

test("a stale guess is sent again only for the same puzzle still being guessed", () => {
  const pending = { card: "e:1", stale: true };
  assert.equal(resendStale(pending, race), true);
  assert.equal(resendStale({ ...pending, stale: false }, race), false);
  assert.equal(resendStale(pending, { ...race, phase: "reveal" }), false);
  assert.equal(resendStale(pending, { ...race, current: { ...current, key: "e:2" } }), false);
  assert.equal(resendStale(null, race), false);
});

test("the choice screen carries the trophy shelf (scoreboard)", () => {
  const choosing = { ...race, phase: "choosing", current: null };
  const shelf = { title: null, solved: 0, next: 10, next_title: "Emoji Rookies", best: null, badges: [], race: null };
  assert.deepEqual(panel(choosing, names, null, shelf).shelf,
    { empty: true, lines: ["Your shelf fills up as you play."] });
  assert.equal(panel({ ...race, phase: "round_over", current: null, round_winner: "you", results: [] }, names,
    null, shelf).shelf, undefined); // Only on the choice screen.
});
