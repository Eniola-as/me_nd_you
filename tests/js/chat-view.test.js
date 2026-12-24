// How the chat looks (owner, 2026-12-24): runs of messages, times only
// where there was a pause, big emoji, and fitting above the keyboard.
const test = require("node:test");
const assert = require("node:assert/strict");
const { layout, whenLabel, isBigEmoji, fit, tallest, initial } = require("../../static/js/chat-view.js");

const at = (h, m, day = 24) => new Date(2026, 11, day, h, m).toISOString();
const now = new Date(2026, 11, 24, 20, 0);
const plain = (text) => text.replace(/\u202f/g, " ");

test("messages by one person sit together", () => {
  const rows = layout([
    { mine: false, sentAt: at(19, 42) }, { mine: false, sentAt: at(19, 42) },
    { mine: true, sentAt: at(19, 43) }, { mine: true, sentAt: null },
  ], now, "en-US");
  assert.deepEqual(rows.map((r) => [r.first, r.last]), [[true, false], [false, true], [true, false], [false, true]]);
});

test("a reply starts a run of its own", () => {
  const rows = layout([{ mine: true, sentAt: at(19, 42) }, { mine: true, sentAt: at(19, 43), replyTo: { id: 1 } }], now);
  assert.deepEqual(rows.map((r) => [r.first, r.last]), [[true, true], [true, true]]);
});

test("a time shows first, after an hour's pause, and on a new day, and splits a run", () => {
  const rows = layout([
    { mine: true, sentAt: at(23, 50, 23) }, { mine: true, sentAt: at(0, 5) },
    { mine: true, sentAt: at(0, 50) }, { mine: true, sentAt: at(1, 50) },
  ], now, "en-US");
  assert.deepEqual(rows.map((r) => r.when && plain(r.when)),
    ["Yesterday 11:50 PM", "Today 12:05 AM", null, "Today 1:50 AM"]);
  assert.deepEqual(rows.map((r) => r.last), [true, false, true, true]);
});

test("older days are named, then dated, with the year once it's another one", () => {
  const label = (...d) => plain(whenLabel(new Date(...d), now, "en-US"));
  assert.equal(label(2026, 11, 21, 18, 3), "Mon 6:03 PM");
  assert.equal(label(2026, 9, 15, 8, 42), "Oct 15 8:42 AM");
  assert.equal(label(2025, 9, 15, 8, 42), "Oct 15, 2025 8:42 AM");
});

test("one to three emoji are shown big", () => {
  for (const text of ["❤️", "😂😂😂", " 👋 ", "👩‍❤️‍👨", "🇳🇬", "👍🏾"]) assert.equal(isBigEmoji(text), true, text);
  for (const text of ["", "ok 😂", "😂😂😂😂", "123", "#", "©", null]) assert.equal(isBigEmoji(text), false, String(text));
});

test("while typing, the chat fills the part of the screen above the keyboard", () => {
  // An iPhone that pushed the page up by 300: the name would be off the top.
  assert.deepEqual(fit({ page: 844, height: 447.6, top: 300, typing: true }), { top: 300, height: 448 });
  assert.deepEqual(fit({ page: 844, height: 447, top: 0, typing: true }), { top: 0, height: 447 });
});

test("without a keyboard, or when zoomed in, the chat keeps its own place", () => {
  assert.equal(fit({ page: 844, height: 447, top: 24, typing: false }), null); // Stale after it closed.
  assert.equal(fit({ page: 844, height: 800, top: 0, typing: true }), null); // Only a browser bar.
  assert.equal(fit({ page: 844, height: 422, top: 0, scale: 2, typing: true }), null);
});

test("the letter for a name", () => {
  assert.deepEqual([initial("ada"), initial(" Élodie"), initial("🦊 Fox"), initial("")], ["A", "É", "🦊", "?"]);
});

test("an iPhone app that shrinks its window for the keyboard still gets a chat that fits", () => {
  const page = tallest();
  page(390, 844); // Before typing.
  // The owner's iPhone, 2026-12-24: the window says 448 too, so comparing the two saw no keyboard.
  assert.deepEqual(fit({ page: page(390, 448), height: 448, top: 396, typing: true }), { top: 396, height: 448 });
  assert.equal(fit({ page: page(844, 390), height: 390, top: 0, typing: true }), null); // Turned sideways: starts again.
});
