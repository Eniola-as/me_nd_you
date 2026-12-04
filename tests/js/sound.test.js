// Game sounds (owner, 2026-11-28): one engine (static/js/sound/engine.js),
// the play-style sound states and cues every Race / Team up game shares
// (static/js/sound/play-style.js), and Emoji Decoder's own sound set.
const test = require("node:test");
const assert = require("node:assert/strict");
const { createSoundEngine, isOn, setOn, nextBeat, KEY } = require("../../static/js/sound/engine.js");
const { chooseLayers, pitchStep, cuesFor, createCueTracker, countdownRate, celebrationFor } =
  require("../../static/js/sound/play-style.js");
const emojiSet = require("../../static/js/sound/emoji-decoder-set.js");

const current = { key: "e:1", emoji: "🦁👑", difficulty: "easy" };
const race = {
  style: "race", phase: "guessing", round: 1, number: 1, total: 10, current, final: false, my_score: 0,
  partner_score: 0, streak: 0, guesses: [], hint: null, solved: null,
  partner: { guessed: 0, hinted: false, solved: false, out: false, tries_left: 3 }, outcome: null,
};
const team = {
  style: "team", phase: "guessing", round: 1, number: 1, total: 10, current, final: false, team_score: 0,
  streak: 0, guesses: [], hint: null, possible_so_far: 0, round_possible: 30, outcome: null,
};
const fresh = () => ({});

// --- Which music layers play ---------------------------------------------

test("the calm base plays in every part of the game", () => {
  for (const phase of ["choosing", "guessing", "reveal", "ready", "round_over"]) {
    assert.deepEqual(chooseLayers({ ...race, phase }, {}, fresh()).layers, ["base"], phase);
  }
});

test("Race: close race within 2 points, but only after 2 puzzles", () => {
  assert.deepEqual(chooseLayers({ ...race, number: 2, my_score: 2, partner_score: 2 }, {}, fresh()).layers,
    ["base"]); // Only 1 puzzle played.
  assert.deepEqual(chooseLayers({ ...race, number: 3, my_score: 4, partner_score: 2 }, {}, fresh()).layers,
    ["base", "close"]);
  assert.deepEqual(chooseLayers({ ...race, phase: "reveal", number: 2, my_score: 3, partner_score: 2 }, {},
    fresh()).layers, ["base", "close"]); // The reveal of the 2nd: 2 played.
  assert.deepEqual(chooseLayers({ ...race, number: 3, my_score: 5, partner_score: 2 }, {}, fresh()).layers,
    ["base"]); // 3 apart: neither.
});

test("Race: a lead of 6 or more goes softer, never more intense", () => {
  const relaxed = chooseLayers({ ...race, number: 5, my_score: 2, partner_score: 8 }, {}, fresh()).layers;
  assert.deepEqual(relaxed, ["base", "relaxed"]);
  assert.deepEqual(chooseLayers({ ...race, number: 5, my_score: 2, partner_score: 7 }, {}, fresh()).layers,
    ["base"]); // 5 apart: neither close nor relaxed.
  assert.equal(emojiSet.layers.relaxed.ducks.base < 1, true); // The base itself drops.
  assert.ok(emojiSet.layers.relaxed.gain < emojiSet.layers.base.gain);
});

test("Team up never gets the Race layers", () => {
  assert.deepEqual(chooseLayers({ ...team, number: 5 }, { best: null }, fresh()).layers, ["base"]);
});

test("the final puzzle's tension plays only while it's being guessed", () => {
  const apart = { ...race, number: 10, final: true, my_score: 3 }; // 3 apart: not close, not relaxed.
  assert.deepEqual(chooseLayers(apart, {}, fresh()).layers, ["base", "final"]);
  assert.deepEqual(chooseLayers({ ...apart, phase: "reveal" }, {}, fresh()).layers, ["base"]);
  assert.deepEqual(chooseLayers({ ...race, number: 10, final: true }, {}, fresh()).layers, ["base", "close", "final"]);
});

test("the countdown ticks in the last 10 seconds only, faster towards 0", () => {
  assert.deepEqual([30, 11, 10, 7, 6, 4, 3, 1, 0].map((s) => countdownRate(s)), [0, 0, 1, 1, 2, 2, 4, 4, 0]);
  assert.equal(chooseLayers(race, { secondsLeft: 9 }, fresh()).countdown, 1);
  assert.equal(chooseLayers({ ...race, phase: "reveal" }, { secondsLeft: 2 }, fresh()).countdown, 0);
  assert.equal(chooseLayers(race, { secondsLeft: null }, fresh()).countdown, 0);
});

// --- On pace (Team up) and its guards ------------------------------------

function pace(number, teamScore, possible, memory, best = 20) {
  return chooseLayers({ ...team, number, team_score: teamScore, possible_so_far: possible }, { best }, memory);
}

test("on pace: the round so far is at least the best round's share", () => {
  const memory = fresh();
  assert.deepEqual(pace(3, 5, 6, memory).layers, ["base", "onPace"]); // 5 >= 20 x 6/30 = 4.
  assert.deepEqual(pace(3, 3, 6, fresh()).layers, ["base"]); // 3 < 4.
  assert.deepEqual(pace(3, 4, 6, fresh()).layers, ["base", "onPace"]); // Exactly on pace counts.
  assert.deepEqual(pace(5, 9, 12, fresh(), null).layers, ["base"]); // No best yet: never on pace.
});

test("on pace switches on only from the 3rd puzzle", () => {
  assert.deepEqual(pace(1, 2, 0, fresh()).layers, ["base"]);
  assert.deepEqual(pace(2, 4, 2, fresh()).layers, ["base"]);
  assert.deepEqual(pace(3, 4, 4, fresh()).layers, ["base", "onPace"]);
});

test("once it changes, it holds for at least one full puzzle", () => {
  const memory = fresh();
  assert.deepEqual(pace(3, 6, 6, memory).layers, ["base", "onPace"]); // On during puzzle 3.
  assert.deepEqual(pace(3, 0, 6, memory).layers, ["base", "onPace"]); // Still puzzle 3: held.
  assert.deepEqual(pace(4, 6, 12, memory).layers, ["base"]); // Puzzle 4: off (6 < 8).
  assert.deepEqual(pace(4, 9, 12, memory).layers, ["base"]); // Held off through puzzle 4.
  assert.deepEqual(pace(5, 10, 14, memory).layers, ["base", "onPace"]); // Puzzle 5: 10 >= 20 x 14/30 = 9.33.
});

test("a new round starts the on-pace memory again", () => {
  const memory = fresh();
  pace(3, 6, 6, memory);
  assert.deepEqual(chooseLayers({ ...team, round: 2, number: 1, team_score: 0, possible_so_far: 0 }, { best: 20 },
    memory).layers, ["base"]);
});

// --- The streak's pitch ---------------------------------------------------

test("each correct answer past 3 in a row is one step higher, capped; a miss starts again", () => {
  assert.deepEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 12].map(pitchStep), [0, 0, 0, 1, 2, 3, 4, 5, 5, 5]);
  assert.equal(pitchStep(0), 0);
});

test("the correct cue carries the streak's step, Race (counted at the end) and Team up (already counted)", () => {
  const raceBefore = { ...race, streak: 4, guesses: [] };
  const raceAfter = { ...race, streak: 4, solved: 1, guesses: [{ text: "lion king", result: "correct" }] };
  assert.deepEqual(cuesFor(raceBefore, raceAfter), [{ cue: "correct", step: 2 }]); // The 5th in a row.
  const teamBefore = { ...team, streak: 4 };
  const teamAfter = { ...team, phase: "reveal", streak: 5,
    guesses: [{ by: "you", text: "lion king", result: "correct" }], outcome: { timed_out: false } };
  assert.deepEqual(cuesFor(teamBefore, teamAfter), [{ cue: "correct", step: 2 }]);
  const missed = { ...race, streak: 0, guesses: [{ text: "lion king", result: "correct" }], solved: 1 };
  assert.deepEqual(cuesFor({ ...race, streak: 0 }, missed), [{ cue: "correct", step: 0 }]);
});

// --- Cues from one state to the next -------------------------------------

test("wrong and So close! are different cues; a hint, the partner's solve and time's up have their own", () => {
  assert.deepEqual(cuesFor(race, { ...race, guesses: [{ text: "x", result: "wrong" }] }), [{ cue: "wrong" }]);
  assert.deepEqual(cuesFor(race, { ...race, guesses: [{ text: "x", result: "close" }] }), [{ cue: "close" }]);
  assert.deepEqual(cuesFor(race, { ...race, hint: "Disney" }), [{ cue: "hint" }]);
  assert.deepEqual(cuesFor(race, { ...race, partner: { ...race.partner, hinted: true } }), [{ cue: "hint" }]);
  assert.deepEqual(cuesFor(race, { ...race, partner: { ...race.partner, solved: true, guessed: 1 } }),
    [{ cue: "partner_got_it" }]);
  assert.deepEqual(cuesFor(race, { ...race, phase: "reveal", outcome: { timed_out: true } }),
    [{ cue: "times_up" }]);
  assert.deepEqual(cuesFor(race, { ...race, partner: { ...race.partner, guessed: 1 } }), []); // A guess: silent.
});

test("Team up: the teammate's guesses sound too, and their solve is 'teammate got it'", () => {
  const close = { ...team, guesses: [{ by: "partner", text: "x", result: "close" }] };
  assert.deepEqual(cuesFor(team, close), [{ cue: "close" }]);
  const solved = { ...team, phase: "reveal", streak: 1, guesses: [{ by: "partner", text: "x", result: "correct" }],
    outcome: { timed_out: false } };
  assert.deepEqual(cuesFor(team, solved), [{ cue: "partner_got_it" }]);
});

test("the final puzzle is announced when it starts, and the ends are celebrated", () => {
  const last = { ...race, number: 10, final: true, current: { key: "e:9" } };
  assert.deepEqual(cuesFor({ ...race, phase: "reveal", number: 9 }, last), [{ cue: "final" }]);
  assert.deepEqual(cuesFor({ ...race, phase: "ready", current: null, number: 10 }, last), [{ cue: "final" }]);
  const over = { ...race, phase: "round_over", current: null, round_winner: "you", game_over: false };
  assert.deepEqual(cuesFor({ ...race, phase: "reveal" }, over), [{ cue: "round_won" }]);
  assert.deepEqual(cuesFor({ ...race, phase: "reveal" }, { ...over, round_winner: "partner" }), []);
  assert.deepEqual(cuesFor({ ...race, phase: "reveal" }, { ...over, round: 3, game_over: true, game_winner: "tie" }),
    [{ cue: "game_won" }]);
  assert.deepEqual(cuesFor({ ...race, phase: "reveal" }, { ...over, round: 3, game_over: true,
    game_winner: "partner" }), []); // Only the winner (or both, in a tie) celebrates.
  const teamOver = { ...team, phase: "round_over", current: null, new_best: true, game_over: false };
  assert.deepEqual(cuesFor({ ...team, phase: "reveal" }, teamOver), [{ cue: "round_won" }]);
  assert.deepEqual(cuesFor({ ...team, phase: "reveal" }, { ...teamOver, new_best: false, round: 3, game_over: true }),
    [{ cue: "game_won" }]);
});

test("confetti: a small burst for a round won or a new best, a bigger one for the game", () => {
  assert.equal(celebrationFor("round_won"), "small");
  assert.equal(celebrationFor("badge"), null); // A badge: the sound only, no confetti (owner, 3 Dec 2026).
  assert.equal(celebrationFor("game_won"), "big");
  for (const cue of ["correct", "wrong", "close", "partner_got_it", "hint", "times_up", "final"]) {
    assert.equal(celebrationFor(cue), null, cue);
  }
});

test("a cue for one puzzle never fires for the next", () => {
  const next = { ...race, number: 2, current: { key: "e:2" }, guesses: [] };
  assert.deepEqual(cuesFor({ ...race, guesses: [{ text: "x", result: "wrong" }] }, next), []);
  // Several changes can arrive as one update: the new puzzle's guesses aren't the old one's.
  const busy = { ...next, guesses: [{ text: "y", result: "wrong" }, { text: "z", result: "close" }] };
  assert.deepEqual(cuesFor({ ...race, guesses: [{ text: "x", result: "wrong" }] }, busy), []);
});

// --- No doubles after a reconnect or reload -------------------------------

test("the first state (a load or reload) only sets where things stand", () => {
  const tracker = createCueTracker();
  assert.deepEqual(tracker.next({ version: 9, state: { ...race, guesses: [{ text: "x", result: "wrong" }] } }), []);
  assert.deepEqual(tracker.next({ version: 10, state: { ...race, guesses: [{ text: "x", result: "wrong" },
    { text: "y", result: "close" }] } }), [{ cue: "close" }]);
});

test("the same version again (a resend) is silent", () => {
  const tracker = createCueTracker();
  tracker.next({ version: 1, state: race });
  const after = { version: 2, state: { ...race, guesses: [{ text: "x", result: "wrong" }] } };
  assert.deepEqual(tracker.next(after), [{ cue: "wrong" }]);
  assert.deepEqual(tracker.next(after), []);
  assert.deepEqual(tracker.next({ version: 1, state: race }), []);
});

test("after a reconnect, whatever happened meanwhile is not played late", () => {
  const tracker = createCueTracker();
  tracker.next({ version: 1, state: race });
  tracker.rebase(); // The socket opened again.
  const meanwhile = { ...race, phase: "reveal", outcome: { timed_out: true },
    partner: { ...race.partner, solved: true } };
  assert.deepEqual(tracker.next({ version: 5, state: meanwhile }), []);
  assert.deepEqual(tracker.next({ version: 6, state: { ...meanwhile, phase: "round_over", round_winner: "you",
    current: null } }), [{ cue: "round_won" }]); // Live again from here.
});

// --- Mute, kept on this device ---------------------------------------------

function memoryStorage() {
  const data = {};
  return { getItem: (k) => (k in data ? data[k] : null), setItem: (k, v) => { data[k] = String(v); } };
}
const brokenStorage = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };

test("sounds are on by default; off is remembered on this device", () => {
  const storage = memoryStorage();
  assert.equal(isOn(storage), true);
  setOn(storage, false);
  assert.equal(isOn(storage), false);
  assert.equal(storage.getItem(KEY), "off");
  setOn(storage, true);
  assert.equal(isOn(storage), true);
});

test("blocked storage: still on by default, and nothing breaks", () => {
  assert.equal(isOn(brokenStorage), true);
  assert.doesNotThrow(() => setOn(brokenStorage, false));
  assert.equal(isOn(null), true);
});

// --- The engine, with a stand-in for the browser's audio ------------------

function fakeAudio() {
  const made = [];
  function param(value) {
    const calls = [];
    return { value, calls, setValueAtTime: (v, t) => calls.push(["set", v, t]),
      linearRampToValueAtTime: (v, t) => calls.push(["ramp", v, t]),
      cancelScheduledValues: (t) => calls.push(["cancel", t]) };
  }
  function node() {
    return { connect() { return this; }, disconnect() {}, gain: param(1), frequency: param(440), Q: param(1),
      type: "", start() {}, stop() {}, buffer: null };
  }
  class FakeContext {
    constructor() {
      made.push(this);
      this.currentTime = 0;
      this.state = "suspended";
      this.destination = node();
      this.sampleRate = 8000;
    }
    resume() { this.state = "running"; return Promise.resolve(); }
    createGain() { return node(); }
    createOscillator() { return node(); }
    createBiquadFilter() { return node(); }
    createBufferSource() { return node(); }
    createBuffer(channels, length) { return { getChannelData: () => new Float32Array(length) }; }
  }
  return { FakeContext, made };
}

test("no audio before the first tap; then the iPhone 'ambient' session, so the silent switch silences it", () => {
  const { FakeContext, made } = fakeAudio();
  const nav = { audioSession: { type: "auto" } };
  const engine = createSoundEngine({ AudioContextImpl: FakeContext, storage: memoryStorage(), nav,
    every: () => 0, stopEvery: () => {} });
  engine.register("emoji", emojiSet);
  engine.play("correct", { step: 0 }); // Before any tap: nothing.
  assert.equal(made.length, 0);
  engine.unlock();
  assert.equal(made.length, 1);
  assert.equal(made[0].state, "running");
  assert.equal(nav.audioSession.type, "ambient");
  engine.unlock();
  assert.equal(made.length, 1); // One context only.
});

test("muting takes effect at once and is remembered; unmuting restores the volume", () => {
  const { FakeContext, made } = fakeAudio();
  const storage = memoryStorage();
  const engine = createSoundEngine({ AudioContextImpl: FakeContext, storage, nav: {}, every: () => 0,
    stopEvery: () => {} });
  engine.register("emoji", emojiSet);
  engine.unlock();
  const master = engine.master();
  engine.setOn(false);
  assert.deepEqual(master.gain.calls.at(-1), ["set", 0, made[0].currentTime]);
  assert.equal(isOn(storage), false);
  assert.equal(engine.isOn(), false);
  engine.setOn(true);
  assert.deepEqual(master.gain.calls.at(-1), ["set", engine.VOLUME, made[0].currentTime]);
});

test("layers fade in and out over one beat, starting on the beat", () => {
  const { FakeContext, made } = fakeAudio();
  const engine = createSoundEngine({ AudioContextImpl: FakeContext, storage: memoryStorage(), nav: {},
    every: () => 0, stopEvery: () => {} });
  engine.register("emoji", emojiSet);
  engine.unlock();
  const beat = 60 / emojiSet.bpm;
  made[0].currentTime = 1.0;
  engine.setLayers(["base", "close"], 0);
  const close = engine.layerGain("close");
  const start = nextBeat(1.0, engine.startedAt(), emojiSet.bpm);
  assert.ok(start >= 1.0 && start - 1.0 <= beat + 1e-9);
  assert.equal(Math.abs(((start - engine.startedAt()) / beat) - Math.round((start - engine.startedAt()) / beat)) < 1e-9,
    true); // On a beat.
  const ramp = close.gain.calls.find((c) => c[0] === "ramp");
  assert.deepEqual([ramp[1], Math.round((ramp[2] - start) * 1000) / 1000],
    [emojiSet.layers.close.gain, Math.round(beat * 1000) / 1000]);
  const calls = close.gain.calls.length;
  engine.setLayers(["base", "close"], 0); // Nothing changed: no new fade.
  assert.equal(close.gain.calls.length, calls);
  // Layers never asked for stay silent and unscheduled: no fade, no notes.
  for (const name of ["relaxed", "onPace", "final"]) {
    assert.equal(engine.layerGain(name).audible, false, name);
    assert.equal(engine.layerGain(name).gain.calls.filter((c) => c[0] === "ramp").length, 0, name);
  }
});

test("relaxed: the base itself fades down, not only the pad in", () => {
  const { FakeContext } = fakeAudio();
  const engine = createSoundEngine({ AudioContextImpl: FakeContext, storage: memoryStorage(), nav: {},
    every: () => 0, stopEvery: () => {} });
  engine.register("emoji", emojiSet);
  engine.unlock();
  engine.setLayers(["base"], 0);
  engine.setLayers(["base", "relaxed"], 0);
  const ramps = engine.layerGain("base").gain.calls.filter((c) => c[0] === "ramp").map((c) => c[1]);
  assert.deepEqual(ramps, [emojiSet.layers.base.gain, emojiSet.layers.base.gain * emojiSet.layers.relaxed.ducks.base]);
});

test("the next beat after a time, on the set's tempo", () => {
  assert.equal(nextBeat(0, 0, 120), 0);
  assert.equal(nextBeat(0.1, 0, 120), 0.5);
  assert.equal(nextBeat(0.5, 0, 120), 0.5);
  assert.equal(nextBeat(2.6, 1, 60), 3);
});

test("Emoji Decoder's set: one tempo and key, every layer and every cue", () => {
  assert.ok(emojiSet.bpm >= 80 && emojiSet.bpm <= 110); // Calm.
  assert.deepEqual(Object.keys(emojiSet.layers).sort(), ["base", "close", "final", "onPace", "relaxed"]);
  for (const cue of ["correct", "wrong", "close", "partner_got_it", "hint", "times_up", "final", "round_won",
    "game_won"]) {
    assert.equal(typeof emojiSet.stingers[cue], "function", cue);
  }
  assert.equal(typeof emojiSet.countdown, "function");
  // Every note comes from the one key.
  for (const hz of emojiSet.notesUsed()) assert.ok(emojiSet.inKey(hz), `${hz} Hz`);
});

test("every layer and every stinger plays only notes of the key (a note outside it can't be played)", () => {
  const { FakeContext } = fakeAudio();
  const ctx = new FakeContext();
  const out = ctx.createGain();
  for (const [name, layer] of Object.entries(emojiSet.layers)) {
    assert.doesNotThrow(() => {
      for (let step = 0; step < 64; step++) layer.step(ctx, out, step * 0.16, step, 0.65);
    }, name);
  }
  for (const cue of Object.keys(emojiSet.stingers)) {
    for (const step of [0, 5]) assert.doesNotThrow(() => emojiSet.stingers[cue](ctx, out, 0, { step }), cue);
  }
  assert.doesNotThrow(() => emojiSet.countdown(ctx, out, 0, 4));
});

test("a badge earned at a round's end plays the round-won sound, once, never with confetti", () => {
  const news = { badges: ["Double final"], title: null };
  const teamOver = { ...team, phase: "round_over", current: null, new_best: false, game_over: false, news };
  assert.deepEqual(cuesFor({ ...team, phase: "reveal" }, teamOver), [{ cue: "badge" }]);
  // Already celebrating (a new best, a win): no second sound.
  assert.deepEqual(cuesFor({ ...team, phase: "reveal" }, { ...teamOver, new_best: true }), [{ cue: "round_won" }]);
  const raceLost = { ...race, phase: "round_over", current: null, round_winner: "partner", game_over: false, news };
  assert.deepEqual(cuesFor({ ...race, phase: "reveal" }, raceLost), [{ cue: "badge" }]);
  assert.deepEqual(cuesFor({ ...team, phase: "reveal" }, { ...teamOver, news: null }), []);
  assert.deepEqual(cuesFor({ ...team, phase: "reveal" }, { ...teamOver, news: { badges: [], title: "Emoji Rookies" } }),
    []); // A title alone: no sound.
});

test("the badge sound is the round-won sound", () => {
  assert.equal(emojiSet.stingers.badge, emojiSet.stingers.round_won);
});
