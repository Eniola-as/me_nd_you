// Emoji Decoder draws its emoji with Noto images (owner, 2026-11-29). Words
// stay text; each emoji becomes one image, or the phone's own emoji if the
// image can't load.
const test = require("node:test");
const assert = require("node:assert/strict");
const { parts, keyOf, render } = require("../../static/js/emoji-images.js");

const keys = (text) => parts(text).filter((p) => p.key).map((p) => p.key);

test("one image per emoji, variation marks dropped (same keys as game/emoji.py)", () => {
  assert.deepEqual(keys("🦁👑"), ["1f981", "1f451"]);
  assert.deepEqual(keys("❄️👸🏼👸🏼"), ["2744", "1f478-1f3fc", "1f478-1f3fc"]);
  assert.deepEqual(keys("⛰️🪨🇳🇬"), ["26f0", "1faa8", "1f1f3-1f1ec"]);
  assert.deepEqual(keys("🐀👨‍🍳"), ["1f400", "1f468-200d-1f373"]);
  assert.deepEqual(keys("🏃‍♂️4️⃣2️⃣"), ["1f3c3-200d-2642", "34-20e3", "32-20e3"]);
  assert.deepEqual(keys("👩🏾👦🏾👦🏾👦🏾👦🏾👦🏾"), ["1f469-1f3fe", ...Array(5).fill("1f466-1f3fe")]);
  assert.equal(keyOf("🎉"), "1f389");
  assert.equal(keyOf("🏆"), "1f3c6");
});

test("words, numbers and points stay text", () => {
  assert.deepEqual(parts("Last one: 🦁👑 The Lion King"), [
    { text: "Last one: " },
    { key: "1f981", text: "🦁" },
    { key: "1f451", text: "👑" },
    { text: " The Lion King" },
  ]);
  assert.deepEqual(parts("🚢🧊💔 Titanic: you +2 · Ben +0").filter((p) => !p.key), [{ text: " Titanic: you +2 · Ben +0" }]);
  assert.deepEqual(parts("Round 3 · Team 12"), [{ text: "Round 3 · Team 12" }]);
  assert.deepEqual(parts("Round 3 · Team 12 – 50% …"), [{ text: "Round 3 · Team 12 – 50% …" }]);
  // Better half: "½" isn't an emoji, it stays text.
  assert.deepEqual(parts("👍½"), [{ key: "1f44d", text: "👍" }, { text: "½" }]);
  assert.deepEqual(parts(""), []);
});

function fakeDocument() {
  const node = (tag) => ({
    tag, attrs: {}, children: [], className: "",
    setAttribute(k, v) { this.attrs[k] = v; },
    replaceChildren(...kids) { this.children = kids; },
    replaceWith(other) { this.replacedBy = other; },
  });
  return {
    createElement: node,
    createTextNode: (text) => ({ tag: "#text", text }),
  };
}

test("render: images for emoji, text for words, each image read as its emoji", () => {
  const doc = fakeDocument();
  const el = doc.createElement("p");
  render(el, "Last one: 🦁👑 The Lion King", "/static/emoji/noto/", doc);
  assert.deepEqual(el.children.map((c) => c.tag), ["#text", "img", "img", "#text"]);
  const lion = el.children[1];
  assert.equal(lion.src, "/static/emoji/noto/1f981.svg");
  // Screen readers name the emoji from its alt, as they would the character.
  assert.equal(lion.alt, "🦁");
  assert.equal(lion.className, "emoji-img");
  assert.equal(lion.attrs["aria-hidden"], undefined);
  assert.equal(el.attrs["aria-label"], undefined);
});

test("render: an image that can't load falls back to the phone's own emoji", () => {
  const doc = fakeDocument();
  const el = doc.createElement("p");
  render(el, "🦁", "/static/emoji/noto/", doc);
  el.children[0].onerror();
  assert.deepEqual(el.children[0].replacedBy, { tag: "#text", text: "🦁" });
});

test("render: plain text gets no images and no label", () => {
  const doc = fakeDocument();
  const el = doc.createElement("p");
  render(el, "Round 1 · You 4 · Ben 6", "/static/emoji/noto/", doc);
  assert.deepEqual(el.children, [{ tag: "#text", text: "Round 1 · You 4 · Ben 6" }]);
  assert.equal(el.attrs["aria-label"], undefined);
});
