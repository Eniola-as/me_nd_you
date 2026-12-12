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

test("the game's end: every round, Play again, Change how you play and Back to games", () => {
  const end = screens.endView({ ...base, phase: "round_over", round: 3, game_over: true, game_winner: "you",
    totals: { mine: 23, partner: 19 }, my_score: 8, partner_score: 7, round_winner: "you", results: [],
    rounds_played: [{ mine: 9, partner: 4 }, { mine: 6, partner: 8 }, { mine: 8, partner: 7 }] }, names);
  assert.deepEqual([end.title, end.game, end.score],
    ["Game over", "You win the game!", "You 23 · Ben 19"]);
  assert.deepEqual(end.rounds, ["Round 1 · You 9 · Ben 4", "Round 2 · You 6 · Ben 8", "Round 3 · You 8 · Ben 7"]);
  assert.deepEqual(end.button, { action: "new_game", label: "Play again" });
  assert.deepEqual(end.more, [{ action: "change", label: "Change how you play" },
    { action: "games", label: "Back to games" }]);
  const team = screens.endView({ ...base, style: "team", phase: "round_over", round: 3, game_over: true,
    team_score: 8, team_total: 20, new_best: false, results: [], rounds_played: [{ team: 5 }, { team: 7 }, { team: 8 }] },
  names, 9);
  assert.deepEqual([team.game, team.score, team.rounds],
    ["Well played, together!", "Game total: 20",
      ["Round 1 · Team score: 5", "Round 2 · Team score: 7", "Round 3 · Team score: 8"]]);
});

test("a round's end: who won it, the score, and one way on", () => {
  const end = screens.endView({ ...base, phase: "round_over", game_over: false, round_winner: "partner",
    my_score: 4, partner_score: 9, results: [{ emoji: "🦁👑", answer: "The Lion King", my_points: 0,
      partner_points: 2 }] }, names);
  assert.deepEqual([end.title, end.winner, end.score, end.button, end.more],
    ["Round 1 of 3 done", "Ben wins round 1!", "You 4 · Ben 9", { action: "next_round", label: "Next round" }, []]);
  assert.deepEqual(end.results, ["🦁👑 The Lion King: you +0 · Ben +2"]);
});

// Scoreboard checkpoint 3 (owner, 3 Dec 2026): stars, "Your best", "New best!",
// what's new, the Race record, and the trophy shelf. Nothing below the button.
test("stars: drawn from the server's count, none at zero", () => {
  const over = { ...base, style: "team", phase: "round_over", game_over: false, team_score: 18, new_best: false,
    results: [], stars: { round: 2, game: null } };
  assert.equal(screens.endView(over, names, 24).stars, "★★☆");
  assert.equal(screens.endView({ ...over, stars: { round: 3, game: null } }, names, 24).stars, "★★★");
  assert.equal(screens.endView({ ...over, stars: { round: 0, game: null } }, names, 24).stars, "");
  const last = { ...over, round: 3, game_over: true, team_total: 52, stars: { round: 1, game: 3 },
    rounds_played: [{ team: 21 }, { team: 13 }, { team: 18 }] };
  assert.equal(screens.endView(last, names, 24).stars, "★★★"); // The game's, at the game's end.
});

test("Team up: the round score big, Your best small; a new best big; this game's best at the end", () => {
  const over = { ...base, style: "team", phase: "round_over", game_over: false, team_score: 18, new_best: false,
    results: [], stars: { round: 2, game: null } };
  const end = (state, best) => { const e = screens.endView(state, names, best); return [e.winner, e.score]; };
  assert.deepEqual(end(over, 24), ["Round score: 18", "Your best: 24"]); // Owner, 3 Dec 2026.
  assert.deepEqual(end({ ...over, new_best: true }, 18), ["New best!", "Round score: 18"]);
  assert.deepEqual(end(over, null), ["Round score: 18", ""]);
  const last = { ...over, round: 3, game_over: true, team_total: 52, stars: { round: 1, game: 2 },
    rounds_played: [{ team: 21 }, { team: 13 }, { team: 18 }] };
  const gameEnd = screens.endView(last, names, 24);
  assert.deepEqual([gameEnd.game, gameEnd.score, gameEnd.best, gameEnd.bestAccent], ["Well played, together!",
    "Game total: 52", "Best round this game: 21 · Your best: 24", false]);
  const beaten = screens.endView({ ...last, new_best: true }, names, 25);
  assert.deepEqual([beaten.best, beaten.bestAccent], ["New best round: 25!", true]);
});

test("Race: the record between you at the game's end", () => {
  const last = { ...base, phase: "round_over", round: 3, game_over: true, game_winner: "you",
    totals: { mine: 23, partner: 19 }, results: [], rounds_played: [], stars: { round: 1, game: 2 } };
  const shelf = { race: { you: 5, partner: 3, ties: 1 } };
  assert.equal(screens.endView(last, names, null, shelf).best, "Race record: You 5 – 3 Ben · 1 tie");
  assert.equal(screens.endView(last, names, null, { race: { you: 1, partner: 0, ties: 2 } }).best,
    "Race record: You 1 – 0 Ben · 2 ties");
  assert.equal(screens.endView({ ...last, game_over: false, round: 1 }, names, null, shelf).best, "");
});

test("what a round brought: a badge or a title, once, by name", () => {
  const over = { ...base, style: "team", phase: "round_over", game_over: false, team_score: 30, results: [],
    stars: { round: 3, game: null }, news: { badges: ["Perfect round", "Double final"], title: "Emoji Rookies" } };
  assert.equal(screens.endView(over, names, 30).news,
    "New badges: 🏅 Perfect round, 🏅 Double final · New title: Emoji Rookies");
  assert.equal(screens.endView({ ...over, news: { badges: ["Double final"], title: null } }, names, 30).news,
    "New badge: 🏅 Double final");
  assert.equal(screens.endView({ ...over, news: null }, names, 30).news, "");
});

test("the trophy shelf: one quiet line when empty, then the title, best, badges and record", () => {
  const empty = { title: null, solved: 0, next: 10, next_title: "Emoji Rookies", best: null, badges: [], race: null };
  assert.deepEqual(screens.shelfView(empty, names), { empty: true, lines: ["Your shelf fills up as you play."] });
  const started = { ...empty, solved: 4 };
  assert.deepEqual(screens.shelfView(started, names).lines,
    ["4 puzzles solved", "Next title: Emoji Rookies at 10 (6 to go)"]);
  assert.deepEqual(screens.shelfView({ ...empty, solved: 1 }, names).lines,
    ["1 puzzle solved", "Next title: Emoji Rookies at 10 (9 to go)"]);
  const full = { title: "Code Crackers", solved: 63, next: 200, next_title: "Decoder Legends", best: 24,
    badges: ["Perfect round", "Hard, no hint"], race: { you: 5, partner: 3, ties: 0 } };
  assert.deepEqual(screens.shelfView(full, names), { empty: false, lines: [
    "🏆 Code Crackers · 63 puzzles solved",
    "Next title: Decoder Legends at 200 (137 to go)",
    "Team best: 24 · 🏅 Perfect round · 🏅 Hard, no hint", // Owner: 🏅 for badges, ★ only for stars.
    "Race: You 5 – 3 Ben",
  ] });
  const top = { ...full, title: "Decoder Legends", solved: 250, next: null, next_title: null };
  assert.equal(screens.shelfView(top, names).lines[1], "Team best: 24 · 🏅 Perfect round · 🏅 Hard, no hint");
  assert.deepEqual(screens.shelfView(null, names), { empty: true, lines: ["Your shelf fills up as you play."] });
});
