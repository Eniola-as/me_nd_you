// Database reset notice (owner, 2026-11-29): only browsers the pre-reset app
// left something in see it; brand-new visitors never do.
const test = require("node:test");
const assert = require("node:assert/strict");
const { DECISION_KEY, OLD_KEYS, shouldShow, dismiss } = require("../../static/js/reset-notice.js");

function memoryStorage(initial = {}) {
  const data = { ...initial };
  return {
    getItem: (key) => (key in data ? data[key] : null),
    setItem: (key, value) => { data[key] = String(value); },
    data,
  };
}
const brokenStorage = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };

test("the keys the pre-reset app left behind", () => {
  assert.equal(DECISION_KEY, "me-and-you-database-reset-notice-v1");
  assert.deepEqual(OLD_KEYS, ["meYouTourSeen-v1", "hasSeenGuide", "meyou-vibration"]);
});

test("a brand-new visitor never sees it, even after the app sets the same keys", () => {
  const storage = memoryStorage();
  assert.equal(shouldShow(storage, false), false);
  assert.equal(storage.data[DECISION_KEY], "new");
  storage.setItem("meYouTourSeen-v1", "1");
  storage.setItem("hasSeenGuide", "true");
  assert.equal(shouldShow(storage, false), false);
  assert.equal(shouldShow(storage, true), false);
});

for (const key of ["meYouTourSeen-v1", "hasSeenGuide", "meyou-vibration"]) {
  test(`a browser with ${key} from the old app sees it until dismissed`, () => {
    const storage = memoryStorage({ [key]: "1" });
    assert.equal(shouldShow(storage, false), true);
    assert.equal(storage.data[DECISION_KEY], "returning");
    assert.equal(shouldShow(storage, false), true);
    dismiss(storage);
    assert.equal(storage.data[DECISION_KEY], "dismissed");
    assert.equal(shouldShow(storage, false), false);
  });
}

test("an old session cookie alone is enough, and it keeps showing on later pages", () => {
  const storage = memoryStorage();
  assert.equal(shouldShow(storage, true), true);
  // The server drops the stale cookie after the first page.
  assert.equal(shouldShow(storage, false), true);
});

test("a browser that already dismissed the live notice stays dismissed", () => {
  const storage = memoryStorage({ [DECISION_KEY]: "dismissed", hasSeenGuide: "true" });
  assert.equal(shouldShow(storage, true), false);
});

test("with storage blocked, only the old session cookie counts", () => {
  assert.equal(shouldShow(brokenStorage, false), false);
  assert.equal(shouldShow(brokenStorage, true), true);
  assert.doesNotThrow(() => dismiss(brokenStorage));
});
