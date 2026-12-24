// Swipe right to reply (owner, 2026-11-27). Up and down stays a scroll:
// a swipe only counts when the first 10 px of movement is mostly sideways
// and to the right. The message slides up to 64 px; past 56 px it
// "catches" (once: a short vibration), and letting go then starts a reply.
const test = require("node:test");
const assert = require("node:assert/strict");
const { createSwipe, createPeek, LOCK, MAX, CATCH, PEEK } = require("../../static/js/chat-swipe.js");

test("the distances", () => {
  assert.deepEqual([LOCK, CATCH, MAX], [10, 56, 64]);
});

test("a swipe right slides the message, catches past 56 px, and replies on release", () => {
  const swipe = createSwipe();
  swipe.start(100, 200);
  assert.deepEqual(swipe.move(104, 201), { active: false, offset: 0, caught: false, justCaught: false });
  assert.deepEqual(swipe.move(130, 202), { active: true, offset: 30, caught: false, justCaught: false });
  assert.deepEqual(swipe.move(160, 203), { active: true, offset: 60, caught: true, justCaught: true });
  assert.deepEqual(swipe.move(170, 203), { active: true, offset: 64, caught: true, justCaught: false });
  assert.equal(swipe.end(), true);
});

test("letting go before the catch does nothing", () => {
  const swipe = createSwipe();
  swipe.start(0, 0);
  swipe.move(40, 2);
  assert.equal(swipe.end(), false);
});

test("going back below the catch before letting go cancels it", () => {
  const swipe = createSwipe();
  swipe.start(0, 0);
  swipe.move(60, 0);
  assert.equal(swipe.move(30, 0).caught, false);
  assert.equal(swipe.end(), false);
});

test("a mostly vertical start is a scroll, and stays one", () => {
  const swipe = createSwipe();
  swipe.start(0, 0);
  assert.equal(swipe.move(4, 12).active, false);
  assert.equal(swipe.move(80, 14).active, false); // Never turns into a swipe.
  assert.equal(swipe.end(), false);
});

test("a swipe to the left never replies", () => {
  const swipe = createSwipe();
  swipe.start(100, 0);
  assert.equal(swipe.move(80, 0).active, false);
  assert.equal(swipe.move(20, 0).offset, 0);
  assert.equal(swipe.end(), false);
});

test("each swipe starts fresh", () => {
  const swipe = createSwipe();
  swipe.start(0, 0);
  swipe.move(70, 0);
  swipe.end();
  swipe.start(0, 0);
  assert.equal(swipe.move(5, 0).caught, false);
  assert.equal(swipe.end(), false);
});

test("moves without a start are ignored, including after letting go", () => {
  const swipe = createSwipe();
  assert.equal(swipe.move(80, 0).active, false);
  assert.equal(swipe.end(), false);
  swipe.start(0, 0);
  swipe.move(70, 0);
  assert.equal(swipe.end(), true);
  assert.equal(swipe.move(90, 0).active, false); // No new touch: nothing moves.
  assert.equal(swipe.end(), false);
});

test("a swipe to the left slides the list to show the times, and no further", () => {
  const peek = createPeek();
  peek.start(200, 100);
  assert.equal(peek.move(196, 100), 0);
  assert.equal(peek.move(160, 102), -40);
  assert.equal(peek.move(20, 102), -PEEK);
  assert.equal(peek.move(230, 102), 0); // Back past the start.
  peek.end();
  assert.equal(peek.move(20, 100), 0); // No new touch: nothing moves.
});

test("a scroll or a swipe to the right never shows the times", () => {
  const peek = createPeek();
  peek.start(100, 100);
  assert.equal(peek.move(96, 130), 0);
  assert.equal(peek.move(20, 130), 0);
  peek.start(100, 100);
  assert.equal(peek.move(130, 100), 0);
  assert.equal(peek.move(20, 100), 0);
});
