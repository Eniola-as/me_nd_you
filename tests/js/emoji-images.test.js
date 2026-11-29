// Emoji Decoder keeps the device's own emoji (owner, 2026-11-29). Only a
// device that can't draw them properly (a flag comes out as two letters, as
// on Windows) gets Noto images; Apple devices never do. Words stay text;
// each emoji becomes one image, or the device's emoji if it can't load.
const test = require("node:test");
const assert = require("node:assert/strict");
const { parts, keyOf, render, needsImages, draw } = require("../../static/js/emoji-images.js");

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

// A canvas that draws a flag either as a flag or, like Windows, as the same
// two letters it draws with a gap between them.
function fakeCanvas(flags, drawn) {
  let last = "";
  const ctx = {
    clearRect() { last = ""; },
    fillText(text) { last = text; drawn.push(text); },
    getImageData() {
      const shown = flags ? last : last.replace("​", "");
      return { data: Array.from(shown, (c) => c.codePointAt(0) % 256) };
    },
  };
  return { getContext: () => ctx };
}

function fakeDocument({ flags = true, canvas = true } = {}) {
  const drawn = [];
  const node = (tag) => {
    if (tag === "canvas") return canvas ? fakeCanvas(flags, drawn) : {};
    return {
      tag, attrs: {}, children: [], className: "", textContent: "",
      setAttribute(k, v) { this.attrs[k] = v; },
      replaceChildren(...kids) { this.children = kids; },
      replaceWith(other) { this.replacedBy = other; },
    };
  };
  return {
    drawn,
    createElement: node,
    createTextNode: (text) => ({ tag: "#text", text }),
  };
}

const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
const IPAD_DESKTOP = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15";
const MAC_CHROME = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const SAMSUNG = "Mozilla/5.0 (Linux; Android 14; SM-S921B) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/26.0 Chrome/122.0.0.0 Mobile Safari/537.36";
const PIXEL = "Mozilla/5.0 (Linux; Android 15; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36";
const WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";

test("needsImages: native emoji when the device draws a flag as a flag", () => {
  for (const ua of [PIXEL, SAMSUNG, WINDOWS]) {
    const doc = fakeDocument({ flags: true });
    assert.equal(needsImages({ navigator: { userAgent: ua }, document: doc }), false, ua);
    assert.ok(doc.drawn.includes("🇳🇬"), "the check draws the Nigeria flag");
  }
});

test("needsImages: images only when the flag comes out as two letters", () => {
  const doc = fakeDocument({ flags: false });
  assert.equal(needsImages({ navigator: { userAgent: WINDOWS }, document: doc }), true);
});

test("needsImages: Apple devices never get images, whatever the check says", () => {
  for (const [ua, extra] of [[IPHONE, {}], [IPAD_DESKTOP, { maxTouchPoints: 5 }], [MAC_CHROME, {}],
                             ["", { platform: "MacIntel" }], ["", { userAgentData: { platform: "macOS" } }]]) {
    const doc = fakeDocument({ flags: false });
    assert.equal(needsImages({ navigator: { userAgent: ua, ...extra }, document: doc }), false, ua || JSON.stringify(extra));
    assert.deepEqual(doc.drawn, [], "no canvas check on Apple devices");
  }
});

test("needsImages: native when the check can't run", () => {
  const nav = { userAgent: WINDOWS };
  assert.equal(needsImages({ navigator: nav, document: fakeDocument({ canvas: false }) }), false);
  const broken = { createElement() { throw new Error("blocked"); } };
  assert.equal(needsImages({ navigator: nav, document: broken }), false);
});

test("draw: native emoji are left as text and nothing is downloaded", () => {
  const doc = fakeDocument({ flags: true });
  const el = doc.createElement("p");
  draw(el, "Last one: 🦁👑 The Lion King", "/static/emoji/noto/", { navigator: { userAgent: PIXEL }, document: doc });
  assert.equal(el.textContent, "Last one: 🦁👑 The Lion King");
  assert.deepEqual(el.children, []);
});

test("draw: images when the check fails, lazily loaded", () => {
  const doc = fakeDocument({ flags: false });
  const el = doc.createElement("p");
  draw(el, "🦁 Lion", "/static/emoji/noto/", { navigator: { userAgent: WINDOWS }, document: doc });
  assert.deepEqual(el.children.map((c) => c.tag), ["img", "#text"]);
  assert.equal(el.children[0].src, "/static/emoji/noto/1f981.svg");
  assert.equal(el.children[0].loading, "lazy");
});

test("draw: an iPhone keeps Apple's emoji even if the check would fail", () => {
  const doc = fakeDocument({ flags: false });
  const el = doc.createElement("p");
  draw(el, "🇳🇬🦁", "/static/emoji/noto/", { navigator: { userAgent: IPHONE }, document: doc });
  assert.equal(el.textContent, "🇳🇬🦁");
  assert.deepEqual(el.children, []);
});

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
