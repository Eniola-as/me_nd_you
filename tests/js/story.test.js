const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const story = require("../../static/js/story.js");

// A pen that remembers the words it wrote and whether they fit.
function pen() {
  const said = [];
  const quiet = () => {};
  const p = { said, measureText: (t) => ({ width: t.length * Number(/(\d+)px/.exec(p.font)[1]) * 0.55 }), images: 0 };
  p.fillText = (t) => said.push({ t, px: Number(/(\d+)px/.exec(p.font)[1]) });
  p.drawImage = () => { p.images += 1; };
  for (const name of ["save", "restore", "translate", "rotate", "beginPath", "moveTo", "lineTo", "arc", "arcTo", "closePath", "fill", "stroke", "clip"]) p[name] = quiet;
  return p;
}

const FINISHED = [
  { game: "wave", n: 0, of: 10 }, { game: "wave", n: 5, of: 10 }, { game: "wave", n: 10, of: 10 },
  { game: "draw", n: 0, of: 6 }, { game: "draw", n: 3, of: 6, strokes: [{}], solved: true, tries: 1 }, { game: "draw", n: 3, of: 6, strokes: [{}], solved: false, tries: 5 },
  ...["ayo", "truths", "who_knows", "emoji"].flatMap((game) => [{ game, me: 3, them: 1 }, { game, me: 1, them: 3 }, { game, me: 2, them: 2 }]),
  { game: "who_knows", n: 84 }, { game: "emoji", n: 84 },
  ...["truth", "challenge", "questions", "would", "mixed", "spicy"].map((game) => ({ game })),
];

test("all twelve games have a picture, however they ended", () => {
  assert.equal(story.GAMES.length, 12);
  assert.deepEqual([...new Set(FINISHED.map((f) => f.game))].sort(), [...story.GAMES].sort());
  for (const facts of FINISHED) {
    for (const line of story.says(facts)) {
      for (const photo of [null, { width: 400, height: 300 }]) {
        const p = pen();
        story.paint(p, facts, line, "me-nd-you.onrender.com", { photo, paper: () => ({}) });
        const said = p.said.map((s) => s.t);
        for (const words of [...line.big, line.small, line.ask, "me-nd-you.onrender.com"]) assert.ok(said.includes(words), words);
        assert.ok(!said.some((s) => /undefined|NaN|null/.test(s)), said.join(" | "));
        const big = p.said.filter((s) => line.big.includes(s.t));
        assert.equal(new Set(big.map((s) => s.px)).size, 1); // Every big line the same size.
        for (const s of p.said) assert.ok(s.t.length * s.px * 0.55 <= 920, `${s.t} runs off`);
      }
    }
  }
});

test("a win, a loss and a tie each say so, with the true score", () => {
  const small = (facts) => story.says(facts)[0].small;
  assert.match(small({ game: "ayo", me: 28, them: 20 }), /28 to 20/);
  assert.match(small({ game: "ayo", me: 20, them: 28 }), /28 to 20/);
  assert.notDeepEqual(story.says({ game: "ayo", me: 28, them: 20 })[0].big, story.says({ game: "ayo", me: 20, them: 28 })[0].big);
  assert.match(small({ game: "wave", n: 2, of: 10 }), /matched on 2/);
});

test("in a friends space nothing says person, couple or date", () => {
  for (const facts of FINISHED) {
    for (const line of story.says({ ...facts, friends: true })) {
      assert.doesNotMatch([...line.big, line.small, line.ask].join(" "), /(my|your|own) person|couple|still together|date night/i);
    }
  }
});

test("only your own drawing goes on it: the one that took the most guessing", () => {
  const mine = (word, tries, solved) => ({ yours: true, word, strokes: [{ word }], solved, guesses: Array(tries).fill("x") });
  const theirs = { yours: false, word: "secret", strokes: [{ word: "secret" }], solved: false, guesses: ["a", "b", "c"] };
  const got = story.fromDrawings([mine("sun", 1, true), theirs, mine("bus", 3, true)], 2, 6);
  assert.deepEqual(got, { game: "draw", n: 2, of: 6, strokes: [{ word: "bus" }], solved: true, tries: 3 });
  assert.equal(story.fromDrawings([theirs, { yours: true, clue: "hot", strokes: null, guesses: [] }], 1, 6).strokes, undefined);
});

test("a game's end gives the score, and nothing to post when there isn't one", () => {
  assert.deepEqual(story.fromState({ style: "team", team_total: 84, team_score: 20 }, "who_knows", true), { game: "who_knows", n: 84 });
  assert.deepEqual(story.fromState({ style: "race", totals: { mine: 30, partner: 28 } }, "emoji", true), { game: "emoji", me: 30, them: 28 });
  assert.equal(story.fromState({ style: "team", team_total: 0 }, "emoji", true), null);
  assert.equal(story.fromState({ style: "race", totals: { mine: 0, partner: 0 } }, "emoji", true), null);
});

test("nothing is sent anywhere by us", () => {
  const code = fs.readFileSync(path.join(__dirname, "../../static/js/story.js"), "utf8");
  assert.doesNotMatch(code, /fetch\(|XMLHttpRequest|sendBeacon|WebSocket/);
});
