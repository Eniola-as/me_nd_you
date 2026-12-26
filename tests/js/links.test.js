"use strict";
// Links from a game: the page one opens (static/js/shared.js) and the words
// sent with it (static/js/share-link.js).
const test = require("node:test");
const assert = require("node:assert/strict");
const { after } = require("../../static/js/shared.js");
const { whatsapp } = require("../../static/js/share-link.js");

test("three tries, then the answer", () => {
  assert.deepEqual(after(3, 1, { right: false }, "cat"), { over: false, say: "Not \u201ccat\u201d. 2 tries left." });
  assert.deepEqual(after(3, 2, { right: false }, "dog"), { over: false, say: "Not \u201cdog\u201d. 1 try left." });
  assert.deepEqual(after(3, 3, { right: false, answer: "Goat" }, "cow"), { over: true, say: "It was Goat." });
  assert.equal(after(3, 1, { right: true, answer: "Goat" }, "goat").say, "Got it in one! Goat.");
  assert.equal(after(3, 3, { right: true, answer: "Goat" }, "goat").say, "You got it! Goat.");
});

test("WhatsApp gets the words and the link, whole", () => {
  const sent = new URL(whatsapp("6 of 7 so far 😌 Can you two beat that?", "https://x.test/q/ab.cd/"));
  assert.equal(sent.origin, "https://wa.me");
  assert.equal(sent.searchParams.get("text"), "6 of 7 so far 😌 Can you two beat that? https://x.test/q/ab.cd/");
});
