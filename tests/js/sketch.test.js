const test = require("node:test");
const assert = require("node:assert/strict");
const { encode, decode, simplify, count, lasts } = require("../../static/js/sketch.js");

test("points survive the trip and stay on the paper", () => {
  assert.equal(encode([[0, 255], [16.4, 9.6]]), "00ff100a");
  assert.deepEqual(decode("00ff100a"), [[0, 255], [16, 10]]);
  assert.equal(encode([[-5, 999]]), "00ff");
});

test("a straight line needs two points; a corner is kept", () => {
  const straight = Array.from({ length: 50 }, (_, i) => [i, i]);
  assert.deepEqual(simplify(straight), [[0, 0], [49, 49]]);
  assert.deepEqual(simplify([[0, 0], [10, 0], [20, 0], [20, 10], [20, 20]]), [[0, 0], [20, 0], [20, 20]]);
  assert.deepEqual(simplify([[5, 5]]), [[5, 5]]);
  // A loop that ends where it began isn't thrown away.
  const loop = Array.from({ length: 41 }, (_, i) => [100 + 50 * Math.cos((i * Math.PI) / 20), 100 + 50 * Math.sin((i * Math.PI) / 20)]);
  assert.ok(simplify(loop).length > 12);
});

test("playback is never too quick to follow or too long to sit through", () => {
  assert.equal(count([{ p: "00001111" }, { p: "2222" }]), 3);
  assert.equal(lasts(2), 1500);
  assert.equal(lasts(300), 3600);
  assert.equal(lasts(5000), 6000);
});
