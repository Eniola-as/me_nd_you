// Adding to the home screen (owner, 2026-12-12): steps for the visitor's
// device only, a way out of in-app browsers, and the nudge card's timing.
const test = require("node:test");
const assert = require("node:assert/strict");
const g = require("../../static/js/install-guide.js");

const UA = {
  iphoneSafari: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
  iphoneChrome: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0 Mobile/15E148 Safari/604.1",
  ipadDesktop: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15",
  androidChrome: "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
  tiktokAndroid: "Mozilla/5.0 (Linux; Android 13; SM-A135F Build/TP1A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/120.0 Mobile Safari/537.36 trill_340002 BytedanceWebview/d8a21c6",
  tiktokIos: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 musical_ly_34.1.0 JsSdk/2.0 NetType/WIFI Channel/App Store",
  instagramIos: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Instagram 330.0.0.0 (iPhone14,2; iOS 17_5; en_GB)",
  androidWebView: "Mozilla/5.0 (Linux; Android 12; TECNO KG5 Build/SP1A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/119.0 Mobile Safari/537.36",
  macChrome: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
  windowsEdge: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 Edg/131.0",
};

test("each device sees its own steps", () => {
  assert.equal(g.view(UA.iphoneSafari, 5), "ios");
  assert.equal(g.view(UA.iphoneChrome, 5), "ios");
  assert.equal(g.view(UA.ipadDesktop, 5), "ios"); // iPad asking for the desktop site
  assert.equal(g.view(UA.androidChrome, 5), "android");
  assert.equal(g.view(UA.macChrome, 0), "other");
  assert.equal(g.view(UA.ipadDesktop, 0), "other"); // a real Mac: no touch screen
  assert.equal(g.view(UA.windowsEdge, 0), "other");
});

test("in-app browsers are told to open the page in Chrome or Safari", () => {
  assert.equal(g.view(UA.tiktokAndroid, 5), "inapp-android");
  assert.equal(g.view(UA.tiktokIos, 5), "inapp-ios");
  assert.equal(g.view(UA.instagramIos, 5), "inapp-ios");
  assert.equal(g.view(UA.androidWebView, 5), "inapp-android");
  assert.equal(g.inAppBrowser(UA.tiktokAndroid), "TikTok");
  assert.equal(g.inAppBrowser(UA.tiktokIos), "TikTok");
  assert.equal(g.inAppBrowser(UA.instagramIos), "Instagram");
  assert.equal(g.inAppBrowser(UA.androidChrome), null);
  assert.equal(g.inAppBrowser(UA.iphoneSafari), null);
  assert.equal(g.inAppBrowser(""), null);
});

test("Open in Chrome keeps the whole address and falls back to it", () => {
  const href = "https://me-nd-you.onrender.com/accounts/register/?from=tiktok#top";
  const link = g.chromeIntent(href);
  assert.ok(link.startsWith("intent://me-nd-you.onrender.com/accounts/register/?from=tiktok#top#Intent;"));
  assert.ok(link.includes("scheme=https;"));
  assert.ok(link.includes("package=com.android.chrome;"));
  assert.ok(link.includes(`S.browser_fallback_url=${encodeURIComponent(href)};`));
  assert.ok(link.endsWith(";end"));
});

function memoryStorage(initial = {}) {
  const data = { ...initial };
  return { getItem: (k) => (k in data ? data[k] : null), setItem: (k, v) => { data[k] = String(v); }, data };
}

test("the card waits for 5 cards or one finished round", () => {
  const now = 1_000_000;
  assert.equal(g.shouldNudge({ cards: 4, rounds: 0, dismissals: 0, snoozedUntil: 0 }, now), false);
  assert.equal(g.shouldNudge({ cards: 5, rounds: 0, dismissals: 0, snoozedUntil: 0 }, now), true);
  assert.equal(g.shouldNudge({ cards: 0, rounds: 1, dismissals: 0, snoozedUntil: 0 }, now), true);
});

test("Not now waits a week, and three of them stop it for good", () => {
  let state = { cards: 9, rounds: 0, dismissals: 0, snoozedUntil: 0 };
  const now = 1_000_000;
  state = g.dismissed(state, now);
  assert.equal(g.shouldNudge(state, now + g.SNOOZE_MS - 1), false);
  assert.equal(g.shouldNudge(state, now + g.SNOOZE_MS), true);
  state = g.dismissed(g.dismissed(state, now), now);
  assert.equal(state.dismissals, 3);
  assert.equal(g.shouldNudge(state, now + 10 * g.SNOOZE_MS), false);
});

test("the count is kept on this device, and broken storage doesn't break the page", () => {
  const storage = memoryStorage();
  assert.deepEqual(g.readNudge(storage), { cards: 0, rounds: 0, dismissals: 0, snoozedUntil: 0 });
  g.saveNudge(storage, { cards: 3, rounds: 1, dismissals: 0, snoozedUntil: 0 });
  assert.equal(g.readNudge(storage).cards, 3);
  const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };
  assert.deepEqual(g.readNudge(broken), { cards: 0, rounds: 0, dismissals: 0, snoozedUntil: 0 });
  assert.doesNotThrow(() => g.saveNudge(broken, { cards: 1 }));
  assert.deepEqual(g.readNudge(memoryStorage({ "meyou.install.nudge": "not json" })).cards, 0);
});
