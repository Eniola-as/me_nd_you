const test = require("node:test");
const assert = require("node:assert/strict");
const { fit, shrink, STEPS } = require("../../static/js/photo-pick.js");

test("a picture is only ever made smaller, in its own shape", () => {
  assert.deepEqual(fit(4000, 3000, 1280), [1280, 960]);
  assert.deepEqual(fit(3000, 4000, 1280), [960, 1280]);
  assert.deepEqual(fit(300, 200, 1280), [300, 200]);
  assert.deepEqual(fit(9000, 2, 1280), [1280, 1]);
});

const picture = { naturalWidth: 4000, naturalHeight: 3000 };

test("it tries smaller and smaller until one is small enough", async () => {
  const asked = [];
  const blob = await shrink(picture, 200, async (_, size, quality) => {
    asked.push([size[0], quality]);
    return { type: "image/jpeg", size: size[0] > 1024 ? 500 : 150 };
  });
  assert.equal(blob.size, 150);
  assert.deepEqual(asked, STEPS.slice(0, 3));
});

test("nothing is sent when none fits, or the browser gives another kind", async () => {
  assert.equal(await shrink(picture, 1, async () => ({ type: "image/jpeg", size: 5 })), null);
  assert.equal(await shrink(picture, 99, async () => ({ type: "image/png", size: 5 })), null);
  assert.equal(await shrink(picture, 99, async () => null), null);
});
