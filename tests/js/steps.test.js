const { test } = require("node:test");
const assert = require("node:assert");
const { first } = require("../../static/js/steps.js");
const { message } = require("../../static/js/invite-send.js");

test("a form that came back opens on the part with the problem", () => {
  const step = (wrong) => ({ querySelector: () => (wrong ? {} : null) });
  assert.equal(first([step(false), step(true)]), 1);
  assert.equal(first([step(false), step(false)]), 0);
});

test("the dare uses their name only when there is one", () => {
  assert.equal(message("I bet you can't", " Ada "), "Ada, I bet you can't");
  assert.equal(message("I bet you can't", "  "), "I bet you can't");
});
