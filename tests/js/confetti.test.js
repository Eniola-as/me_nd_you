// Confetti and the wrong-guess shake (static/js/confetti.js), and the
// reduced-motion path: a short highlight instead of either.
const test = require("node:test");
const assert = require("node:assert/strict");
const { COLOURS, SIZES, LIFE, makePieces, step, burst, wrongGuess } = require("../../static/js/confetti.js");

function element() {
  const classes = new Set();
  return {
    style: {}, attrs: {}, removed: false, offsetWidth: 0,
    classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c) },
    setAttribute(k, v) { this.attrs[k] = v; },
    remove() { this.removed = true; },
    getContext: () => ({ scale() {}, clearRect() {}, save() {}, restore() {}, translate() {}, rotate() {},
      fillRect() {}, set fillStyle(v) {}, set globalAlpha(v) {} }),
  };
}

function fakeWindow({ reduced = false } = {}) {
  const frames = [];
  const timers = [];
  const appended = [];
  return {
    innerWidth: 390, innerHeight: 664, devicePixelRatio: 2, frames, timers, appended,
    matchMedia: (q) => ({ matches: reduced && q === "(prefers-reduced-motion: reduce)" }),
    requestAnimationFrame: (fn) => frames.push(fn),
    setTimeout: (fn, ms) => timers.push([fn, ms]),
    document: { createElement: () => element(), body: { appendChild: (el) => appended.push(el) } },
  };
}

test("a small burst for a round, a bigger one for the game, in coral, gold and ivory", () => {
  assert.deepEqual(COLOURS, ["#FF4C61", "#FFC857", "#FFF7EC"]);
  const small = makePieces("small", { x: 100, y: 200 });
  const big = makePieces("big", { x: 100, y: 200 });
  assert.equal(small.length, SIZES.small);
  assert.equal(big.length, SIZES.big);
  assert.ok(big.length > small.length * 2);
  assert.deepEqual([...new Set(big.map((p) => p.colour))].sort(), [...COLOURS].sort());
  assert.ok(small.every((p) => p.x === 100 && p.y === 200 && p.vy < 0)); // From one point, upwards.
});

test("pieces fall, and are gone after 2.5 seconds by the clock", () => {
  assert.equal(LIFE, 2500);
  let pieces = makePieces("small", { x: 0, y: 0, random: () => 0.5 });
  const firstVy = pieces[0].vy;
  pieces = step(pieces, 16);
  assert.ok(pieces[0].vy > firstVy); // Gravity.
  pieces = step(pieces, 2400);
  assert.ok(pieces.length > 0);
  pieces = step(pieces, 100);
  assert.equal(pieces.length, 0);
});

test("a slow phone and a fast one move the pieces the same distance in the same time", () => {
  let fast = makePieces("small", { x: 0, y: 0, random: () => 0.5 });
  let slow = makePieces("small", { x: 0, y: 0, random: () => 0.5 });
  for (let i = 0; i < 60; i++) fast = step(fast, 1000 / 60);
  for (let i = 0; i < 30; i++) slow = step(slow, 1000 / 30);
  assert.ok(Math.abs(fast[0].y - slow[0].y) < Math.abs(fast[0].y) * 0.1);
});

for (const fps of [60, 30]) {
  test(`a burst lasts 2.5 seconds at ${fps} frames a second, on its own canvas, out of the way`, () => {
    const win = fakeWindow();
    assert.equal(burst("big", { win }), "confetti");
    const canvas = win.appended[0];
    assert.equal(canvas.attrs["aria-hidden"], "true");
    assert.match(canvas.style.cssText, /pointer-events:none/);
    assert.deepEqual([canvas.width, canvas.height], [780, 1328]); // Sharp on a phone's screen.
    let time = 1000;
    let frames = 0;
    while (win.frames.length && frames < 1000) {
      win.frames.shift()(time);
      time += 1000 / fps;
      frames++;
    }
    assert.equal(canvas.removed, true);
    const lasted = time - 1000;
    assert.ok(lasted >= 2500 && lasted <= 2500 + 2 * (1000 / fps), `${lasted} ms`);
  });
}

test("the 2.5 seconds count from the burst, even when the first frame comes late", () => {
  const win = fakeWindow();
  win.performance = { now: () => 1000 };
  burst("small", { win });
  const canvas = win.appended[0];
  let time = 1300; // The first frame, 300 ms after the burst.
  while (win.frames.length && time < 10000) {
    win.frames.shift()(time);
    time += 1000 / 60;
  }
  assert.equal(canvas.removed, true);
  assert.ok(time - 1000 <= 2500 + 2 * (1000 / 60), `${time - 1000} ms`);
});

test("reduced motion: no confetti, a short highlight instead", () => {
  const win = fakeWindow({ reduced: true });
  const panel = element();
  assert.equal(burst("big", { win, highlight: panel }), "highlight");
  assert.equal(win.appended.length, 0);
  assert.equal(win.frames.length, 0);
  assert.equal(panel.classList.contains("emoji-flash"), true);
  win.timers[0][0]();
  assert.equal(panel.classList.contains("emoji-flash"), false); // Short.
});

test("a wrong guess: the box shakes and the phone gives its short pulse", () => {
  const win = fakeWindow();
  const box = element();
  let pulses = 0;
  assert.equal(wrongGuess(box, { win, pulse: () => pulses++ }), "shake");
  assert.equal(box.classList.contains("emoji-shake"), true);
  assert.equal(pulses, 1);
  win.timers[0][0]();
  assert.equal(box.classList.contains("emoji-shake"), false);
});

test("reduced motion: a wrong guess flashes instead of shaking (the pulse stays)", () => {
  const win = fakeWindow({ reduced: true });
  const box = element();
  let pulses = 0;
  assert.equal(wrongGuess(box, { win, pulse: () => pulses++ }), "highlight");
  assert.equal(box.classList.contains("emoji-shake"), false);
  assert.equal(box.classList.contains("emoji-flash"), true);
  assert.equal(pulses, 1);
});
