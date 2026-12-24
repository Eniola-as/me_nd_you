// Where people get stuck (owner, 2026-12-24): for someone signed in, notes
// which buttons they press and what goes wrong on the page, for the admin
// site (insights/steps.py). A button goes by its own name in the code, never
// by its text, because the text can be something someone wrote.
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.meYouTrail = factory();
})(typeof self !== "undefined" ? self : this, function () {
  // Seldom, because each one costs the server as much as a page.
  const SEND_AT = 40;
  const SEND_EVERY_MS = 2 * 60 * 1000;
  const MOST = 200; // On one page.
  const DEAD_TAPS = 3;
  const DEAD_WITHIN_MS = 1500;
  const DROPS_WITHIN_MS = 3 * 60 * 1000;

  // An address as plain words. A part that isn't one (an invite's secret, a
  // number) is left out.
  const words = (address) => String(address || "").split(/[?#]/)[0].split("/")
    .filter((part) => /^[a-z][a-z-]{0,23}$/.test(part) && part !== "s").join(" ").replace(/-/g, " ");

  // The button's own name: data-step, id, name, or what its form does.
  function nameOf(el) {
    if (!el) return "";
    const form = el.closest && el.closest("form");
    const own = (el.dataset && el.dataset.step) || el.id || el.getAttribute("name") || "";
    if (own) return own;
    if (form && (form.id || form.getAttribute("action"))) return form.id || words(form.getAttribute("action"));
    if (el.tagName === "A") return `open ${words(el.getAttribute("href"))}`.trim();
    return (el.className && String(el.className).split(" ")[0]) || "";
  }

  function createTrail({ send, page, app = false, now = () => Date.now() }) {
    let waiting = [];
    let total = 0;
    let taps = []; // The latest taps on one thing: { name, at, changes }.
    let changes = 0; // How often the page changed.
    let drops = [];

    function add(kind, what) {
      if (total >= MOST) return;
      total++;
      waiting.push({ k: kind, w: what, at: now() });
      if (waiting.length >= SEND_AT || kind !== "tap") flush();
    }
    function flush() {
      if (!waiting.length) return;
      const steps = waiting.map((s) => ({ k: s.k, w: s.w, ago: now() - s.at }));
      waiting = [];
      send({ page: page(), app, steps });
    }
    return {
      flush,
      changed() { changes++; },
      // Three quick taps on one thing, and the page never changed.
      tap(name) {
        const at = now();
        taps = taps.filter((t) => t.name === name && at - t.at < DEAD_WITHIN_MS);
        taps.push({ name, at, changes });
        add("tap", name);
        return () => { // A moment later: did anything happen?
          if (taps.length < DEAD_TAPS || taps[0].changes !== changes) return;
          taps = [];
          add("taps", name);
        };
      },
      error(file, line, kind) {
        const own = String(file || "").split("?")[0].split("/").pop().replace(/\.[0-9a-f]{12}\.js$/, ".js");
        add("error", `${/^[a-z0-9-]+\.js$/.test(own) ? own : "page"}:${Number(line) || 0} ${/^[A-Za-z]+$/.test(kind || "") ? kind : "Error"}`);
      },
      dropped() {
        const at = now();
        drops = drops.filter((d) => at - d < DROPS_WITHIN_MS);
        drops.push(at);
        if (drops.length < 2) return;
        drops = [];
        add("lost", "");
      },
    };
  }

  function start(window) {
    const { document, navigator, location } = window;
    const csrf = () => (document.cookie.match(/(?:^|; )csrftoken=([^;]+)/) || [])[1] || "";
    const trail = createTrail({
      page: () => location.pathname + location.search,
      app: window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true,
      send(body) {
        window.fetch("/api/trail/", {
          method: "POST", credentials: "same-origin", keepalive: true,
          headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() }, body: JSON.stringify(body),
        }).catch(() => {});
      },
    });
    if (window.MutationObserver) {
      new window.MutationObserver(() => trail.changed())
        .observe(document.documentElement, { subtree: true, childList: true, attributes: true, characterData: true });
    }
    document.addEventListener("click", (e) => {
      const el = e.target.closest && e.target.closest("button, a, summary, [role=button], input[type=submit]");
      if (!el) return;
      const check = trail.tap(nameOf(el));
      setTimeout(check, 600);
    }, { capture: true, passive: true });
    window.addEventListener("error", (e) => {
      if (!e.filename || new URL(e.filename, location.href).origin !== location.origin) return; // Not ours.
      trail.error(e.filename, e.lineno, e.error && e.error.name);
    });
    window.addEventListener("unhandledrejection", (e) => {
      const reason = e.reason;
      if (reason && reason.name === "AbortError") return;
      trail.error("", 0, reason && reason.name);
    });
    window.addEventListener("me-you-dropped", () => trail.dropped());
    window.setInterval(trail.flush, SEND_EVERY_MS);
    window.addEventListener("pagehide", trail.flush);
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") trail.flush(); });
    return trail;
  }

  if (typeof document !== "undefined" && document.currentScript && document.currentScript.dataset.trail === "on") start(window);
  return { createTrail, nameOf, start };
});
