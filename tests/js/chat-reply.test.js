// What a reply shows (owner, 2026-11-27): the quote on a sent reply and the
// "Replying to" bar above the typing box.
const test = require("node:test");
const assert = require("node:assert/strict");
const { quoteText, replyBarLabel } = require("../../static/js/chat-reply.js");

test("a quote names whose message it was and shows its first line", () => {
  assert.equal(quoteText({ id: 1, fromYou: false, preview: "See you at 8" }, "Ben"), "Ben: See you at 8");
  assert.equal(quoteText({ id: 1, fromYou: true, preview: "Mine" }, "Ben"), "You: Mine");
  assert.equal(quoteText({ id: 1, fromYou: false, preview: "Hi" }, ""), "Your partner: Hi");
});

test("a quote of a deleted message says so", () => {
  assert.equal(quoteText({ id: 1, gone: true }, "Ben"), "Message no longer available");
});

test("the reply bar says who you're replying to", () => {
  assert.equal(replyBarLabel({ id: 1, mine: false, preview: "Hi" }, "Ben"), "Replying to Ben");
  assert.equal(replyBarLabel({ id: 1, mine: true, preview: "Hi" }, "Ben"), "Replying to yourself");
  assert.equal(replyBarLabel({ id: 1, mine: false, preview: "Hi" }, ""), "Replying to your partner");
});
