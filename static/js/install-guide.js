// Adding Me & You to the home screen (owner, 2026-12-12).
//
// accounts/_install_guide.html (landing, sign-in, sign-up) shows only the
// steps for the visitor's device. accounts/_install_nudge.html (play page,
// space page) shows a small card once someone has played a little.
//
// What each device allows:
// - Android Chrome, Edge, Samsung Internet: the browser fires
//   beforeinstallprompt, and our Install button opens its install popup.
// - iPhone and iPad: no site can install itself; Apple only allows Share,
//   then Add to Home Screen. We show those steps.
// - In-app browsers (TikTok, Instagram, Facebook, Snapchat...): nothing can
//   install from inside them. We ask people to open the page in Chrome or
//   Safari, with a button that does it on Android.
//
// The browser's name is the only signal for these, so this reads the user
// agent. It decides which steps to show, nothing else.
(function (root) {
  const IN_APP = [
    ["TikTok", /musical_ly|BytedanceWebview|TikTok|trill_/i],
    ["Instagram", /Instagram/i],
    ["Facebook", /FBAN|FBAV|FB_IAB|FBIOS/i],
    ["Snapchat", /Snapchat/i],
    ["X", /Twitter/i],
    ["LinkedIn", /LinkedInApp/i],
  ];

  // "ios", "android" or "other". iPads that ask for the desktop site report
  // a Mac, but a Mac has no touch screen.
  function platform(ua, maxTouchPoints) {
    ua = ua || "";
    if (/iPhone|iPad|iPod/i.test(ua) || (/Macintosh/i.test(ua) && maxTouchPoints > 1)) return "ios";
    if (/Android/i.test(ua)) return "android";
    return "other";
  }

  // The app's name when the page is open inside one, else null. An Android
  // web view ("; wv)") can't install either, so it counts as "an app".
  function inAppBrowser(ua) {
    ua = ua || "";
    for (const [name, pattern] of IN_APP) if (pattern.test(ua)) return name;
    if (/Android/i.test(ua) && /; wv\)/.test(ua)) return "an app";
    return null;
  }

  // A link that asks Android to open this page in Chrome, or in the phone's
  // usual browser if Chrome isn't there.
  function chromeIntent(href) {
    const url = new URL(href);
    return `intent://${url.host}${url.pathname}${url.search}${url.hash}` +
      `#Intent;scheme=${url.protocol.replace(":", "")};package=com.android.chrome;` +
      `S.browser_fallback_url=${encodeURIComponent(href)};end`;
  }

  // Which steps to show: "inapp-android", "inapp-ios", "android", "ios" or "other".
  function view(ua, maxTouchPoints) {
    const where = platform(ua, maxTouchPoints);
    if (inAppBrowser(ua)) return where === "other" ? "other" : `inapp-${where}`;
    return where;
  }

  // The nudge card: after 5 cards or one finished round, then again a week
  // after "Not now", and never after the third "Not now".
  const NUDGE_KEY = "meyou.install.nudge";
  const CARDS_NEEDED = 5;
  const SNOOZE_MS = 7 * 24 * 60 * 60 * 1000;
  const MAX_DISMISSALS = 3;

  function readNudge(storage) {
    try {
      const saved = JSON.parse(storage.getItem(NUDGE_KEY) || "{}");
      return { cards: saved.cards || 0, rounds: saved.rounds || 0, dismissals: saved.dismissals || 0,
        snoozedUntil: saved.snoozedUntil || 0 };
    } catch (e) {
      return { cards: 0, rounds: 0, dismissals: 0, snoozedUntil: 0 };
    }
  }

  function saveNudge(storage, state) {
    try { storage.setItem(NUDGE_KEY, JSON.stringify(state)); } catch (e) { /* private mode: just don't remember */ }
  }

  function shouldNudge(state, now) {
    if (state.dismissals >= MAX_DISMISSALS || now < state.snoozedUntil) return false;
    return state.cards >= CARDS_NEEDED || state.rounds >= 1;
  }

  function dismissed(state, now) {
    return { ...state, dismissals: state.dismissals + 1, snoozedUntil: now + SNOOZE_MS };
  }

  const api = { platform, inAppBrowser, chromeIntent, view, readNudge, saveNudge, shouldNudge, dismissed,
    CARDS_NEEDED, SNOOZE_MS, MAX_DISMISSALS };

  if (typeof module === "object" && module.exports) {
    module.exports = api;
    return;
  }
  if (root.meYouInstall) return; // Loaded twice on one page: wire up once.
  root.meYouInstall = api;

  // ---- In the browser ----
  const doc = root.document;
  const nav = root.navigator;

  function installed() {
    return nav.standalone === true ||
      (root.matchMedia && root.matchMedia("(display-mode: standalone)").matches);
  }

  const shown = view(nav.userAgent, nav.maxTouchPoints || 0);
  const appName = inAppBrowser(nav.userAgent);
  let deferredPrompt = null;

  async function promptInstall() {
    if (!deferredPrompt) return false;
    const prompt = deferredPrompt;
    deferredPrompt = null;
    prompt.prompt();
    await prompt.userChoice;
    return true;
  }

  async function copyLink(button) {
    const href = root.location.href;
    let ok = false;
    try {
      await nav.clipboard.writeText(href);
      ok = true;
    } catch (e) {
      const box = doc.createElement("textarea");
      box.value = href;
      box.setAttribute("readonly", "");
      box.style.position = "fixed";
      box.style.opacity = "0";
      doc.body.appendChild(box);
      box.select();
      try { ok = doc.execCommand("copy"); } catch (e2) { ok = false; }
      box.remove();
    }
    const label = button.dataset.label || button.textContent;
    button.dataset.label = label;
    button.textContent = ok ? "Link copied" : "Copy the address above";
    setTimeout(() => { button.textContent = label; }, 2500);
  }

  // Fill in and wire up one block (the guide or the nudge card).
  function setUp(block) {
    for (const part of block.querySelectorAll("[data-for]")) {
      part.hidden = !part.dataset.for.split(" ").includes(shown);
    }
    for (const name of block.querySelectorAll("[data-app-name]")) name.textContent = appName || "this app";
    for (const link of block.querySelectorAll("[data-open-chrome]")) {
      try { link.href = chromeIntent(root.location.href); } catch (e) { link.hidden = true; }
    }
    for (const button of block.querySelectorAll("[data-copy-link]")) {
      button.addEventListener("click", () => copyLink(button));
    }
  }

  function guide() {
    const block = doc.querySelector(".install-guide");
    if (!block) return;
    if (installed()) {
      block.classList.add("is-installed");
      return;
    }
    setUp(block);
    // On Android the button always shows: it opens Chrome's install popup
    // when there is one, and otherwise points at the menu steps.
    const button = doc.getElementById("installBtn");
    if (button) {
      if (shown === "android") button.classList.add("show");
      button.addEventListener("click", async () => {
        if (await promptInstall()) return;
        const steps = block.querySelector('[data-for~="android"]');
        if (steps) {
          steps.classList.add("is-pointed");
          steps.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      });
    }
    root.addEventListener("beforeinstallprompt", () => button && button.classList.add("show"));
    root.addEventListener("appinstalled", () => block.classList.add("is-installed"));
  }

  function nudge() {
    const card = doc.querySelector(".install-nudge");
    if (!card || installed()) return;
    const storage = root.localStorage;
    setUp(card);
    const button = card.querySelector("[data-install]");
    const canPrompt = () => Boolean(deferredPrompt);

    function update() {
      // On a computer the card only offers the browser's own install popup.
      const useful = shown !== "other" || canPrompt();
      card.hidden = !(useful && shouldNudge(readNudge(storage), Date.now()));
      if (button) button.hidden = !canPrompt();
      for (const hint of card.querySelectorAll("[data-no-prompt]")) hint.hidden = shown !== "android" || canPrompt();
    }
    function count(field) {
      const state = readNudge(storage);
      state[field] += 1;
      saveNudge(storage, state);
      update();
    }

    root.addEventListener("meyou:card", () => count("cards"));
    root.addEventListener("meyou:round-end", () => count("rounds"));
    root.addEventListener("beforeinstallprompt", update);
    root.addEventListener("appinstalled", () => { card.hidden = true; });
    card.querySelector("[data-not-now]").addEventListener("click", () => {
      saveNudge(storage, dismissed(readNudge(storage), Date.now()));
      card.hidden = true;
    });
    if (button) {
      button.addEventListener("click", async () => {
        if (await promptInstall()) card.hidden = true;
      });
    }
    update();
  }

  root.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredPrompt = event;
  });
  const start = () => { guide(); nudge(); };
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", start);
  else start();
})(typeof self !== "undefined" ? self : this);
