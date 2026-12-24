// While you're the only one in a space, its page looks every few seconds for
// the other person, and opens the space the moment they join: a couple
// sitting side by side sees it happen. Only while the page is on screen.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    const { api, home } = document.currentScript.dataset;
    factory().start(window, api, home);
  }
})(typeof self !== "undefined" ? self : this, function () {
  const EVERY = 6000;

  async function look(win, api, home) {
    if (win.document.visibilityState !== "visible") return false;
    // Never over something being typed, like a link being pasted.
    const at = win.document.activeElement;
    if (at && at.matches && at.matches("input") && at.value) return false;
    const response = await win.fetch(api, { credentials: "same-origin" }).catch(() => null);
    const data = response && response.ok ? await response.json().catch(() => ({})) : {};
    if (!data.here) return false;
    win.location.assign(home);
    return true;
  }

  function start(win, api, home) {
    const timer = win.setInterval(async () => { if (await look(win, api, home)) win.clearInterval(timer); }, EVERY);
  }

  return { look, start, EVERY };
});
