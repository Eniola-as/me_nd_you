// The screens every Race / Team up game shares (static/js/play-style-screens.js):
// one job per screen, decided by the room's state alone.
const test = require("node:test");
const assert = require("node:assert/strict");
const screens = require("../../static/js/play-style-screens.js");

const names = { partner: "Ben" };
const base = { style: "race", styles: ["race", "team"], round: 1, rounds: 3, number: 3, total: 10, style_by: null,
  ready: { mine: false, partner: false } };

test("one screen at a time: the choice, the game, the reveal, Ready?, the round's end, the game's end", () => {
  assert.equal(screens.screenFor({ ...base, phase: "choosing" }), "choose");
  assert.equal(screens.screenFor({ ...base, phase: "guessing" }), "game");
  assert.equal(screens.screenFor({ ...base, phase: "reveal" }), "reveal");
  assert.equal(screens.screenFor({ ...base, phase: "ready" }), "ready");
  assert.equal(screens.screenFor({ ...base, phase: "round_over", game_over: false }), "round_end");
  assert.equal(screens.screenFor({ ...base, phase: "round_over", game_over: true }), "game_end");
  assert.equal(screens.screenFor(null), "choose");
});

test("the choice: two big cards, the pick marked, and who picked it, live", () => {
  const view = screens.choiceView({ ...base, phase: "choosing" }, names);
  assert.deepEqual(view.styles.map((s) => [s.value, s.label, s.selected]),
    [["race", "Race", true], ["team", "Team up", false]]);
  assert.equal(view.styles[0].about, "Play against each other. First to solve it scores most.");
  assert.equal(view.styles[1].about, "Play together. Share the tries and beat your best round.");
  assert.equal(view.live, "Race is picked. Either of you can change it.");
  assert.equal(screens.choiceView({ ...base, style: "team", style_by: "partner" }, names).live, "Ben picked Team up");
  assert.equal(screens.choiceView({ ...base, style_by: "you" }, names).live, "You picked Race");
});

test("a game can word its own cards", () => {
  const view = screens.choiceView({ ...base }, names, { race: "Who knows the other better?" });
  assert.equal(view.styles[0].about, "Who knows the other better?");
  assert.equal(view.styles[1].about, "Play together. Share the tries and beat your best round.");
});

test("How to play: the first time on this device only; blocked storage shows it, and nothing breaks", () => {
  const data = {};
  const storage = { getItem: (k) => (k in data ? data[k] : null), setItem: (k, v) => { data[k] = v; } };
  assert.equal(screens.seenHowTo(storage, "emoji_decoder"), false);
  screens.markHowTo(storage, "emoji_decoder");
  assert.equal(screens.seenHowTo(storage, "emoji_decoder"), true);
  assert.equal(screens.seenHowTo(storage, "another_game"), false); // Each game its own.
  const blocked = { getItem() { throw new Error("no"); }, setItem() { throw new Error("no"); } };
  assert.equal(screens.seenHowTo(blocked, "emoji_decoder"), false);
  assert.doesNotThrow(() => screens.markHowTo(blocked, "emoji_decoder"));
  assert.equal(screens.seenHowTo(null, "emoji_decoder"), false);
});

test("the game's end: every round, New game, Change how you play and Back to games", () => {
  const end = screens.endView({ ...base, phase: "round_over", round: 3, game_over: true, game_winner: "you",
    totals: { mine: 23, partner: 19 }, my_score: 8, partner_score: 7, round_winner: "you", results: [],
    rounds_played: [{ mine: 9, partner: 4 }, { mine: 6, partner: 8 }, { mine: 8, partner: 7 }] }, names);
  assert.deepEqual([end.title, end.game, end.score],
    ["Game over", "You win the game!", "You 23 · Ben 19"]);
  assert.deepEqual(end.rounds, ["Round 1 · You 9 · Ben 4", "Round 2 · You 6 · Ben 8", "Round 3 · You 8 · Ben 7"]);
  assert.deepEqual(end.button, { action: "new_game", label: "New game" });
  assert.deepEqual(end.more, [{ action: "change", label: "Change how you play" },
    { action: "games", label: "Back to games" }]);
  const team = screens.endView({ ...base, style: "team", phase: "round_over", round: 3, game_over: true,
    team_score: 8, team_total: 20, new_best: false, results: [], rounds_played: [{ team: 5 }, { team: 7 }, { team: 8 }] },
  names, 9);
  assert.deepEqual([team.game, team.score, team.rounds],
    ["Well played, together!", "Game total: 20", ["Round 1 · Team 5", "Round 2 · Team 7", "Round 3 · Team 8"]]);
});

test("a round's end: who won it, the score, and one way on", () => {
  const end = screens.endView({ ...base, phase: "round_over", game_over: false, round_winner: "partner",
    my_score: 4, partner_score: 9, results: [{ emoji: "🦁👑", answer: "The Lion King", my_points: 0,
      partner_points: 2 }] }, names);
  assert.deepEqual([end.title, end.winner, end.score, end.button, end.more],
    ["Round 1 of 3 done", "Ben wins round 1!", "You 4 · Ben 9", { action: "next_round", label: "Next round" }, []]);
  assert.deepEqual(end.results, ["🦁👑 The Lion King: you +0 · Ben +2"]);
});
