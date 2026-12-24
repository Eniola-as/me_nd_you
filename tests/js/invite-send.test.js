const { test } = require("node:test");
const assert = require("node:assert");
const { copy } = require("../../static/js/invite-send.js");

test("copies with the clipboard, and says so when it can't", async () => {
  let copied = "";
  assert.equal(await copy("https://x/invite/#abc", { clipboard: { writeText: async (t) => { copied = t; } } }, {}, {}), true);
  assert.equal(copied, "https://x/invite/#abc");
  assert.equal(await copy("x", {}, {}, {}), false);
});
