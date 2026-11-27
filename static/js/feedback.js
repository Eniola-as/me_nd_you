// Tap feedback (owner, 2026-11-27). Pressing shows itself in CSS
// (accounts/_press.html); on phones that support it (Android), a 10 ms
// tick on every tap and a 25 ms pulse at key moments: answers or picks
// revealed, Done confirmed. iPhones don't support vibration, so they get
// the press effect only. Vibration can be turned off on each device in
// Settings; it's on by default and the choice stays on this device.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.meYouFeedback = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const TICK = 10;
  const PULSE = 25;
  const KEY = "meyou-vibration";
  const TAPPABLE = ["button", "mode-card", "flip-container"];

  function isEnabled(storage) {
    try {
      return storage.getItem(KEY) !== "off";
    } catch (e) {
      return true; // Storage blocked: the default.
    }
  }

  function setEnabled(storage, on) {
    try {
      storage.setItem(KEY, on ? "on" : "off");
    } catch (e) {
      // Not remembered on this device; nothing else to do.
    }
  }

  function vibrate(nav, storage, ms) {
    if (!nav || typeof nav.vibrate !== "function" || !isEnabled(storage)) return false;
    try {
      return Boolean(nav.vibrate(ms));
    } catch (e) {
      return false;
    }
  }

  // Buttons, links styled as buttons, mode tiles and the flip card; never a
  // disabled one (a locked tile is aria-disabled).
  function isTappable(el) {
    if (!el || el.disabled || el.getAttribute("aria-disabled") === "true") return false;
    return el.tagName === "BUTTON" || TAPPABLE.some((name) => el.classList.contains(name));
  }

  // A key moment pulses only when it happens while the page is open: the
  // first value seen for each key (on loading or reconnecting) never does.
  function pulseOnChange(pulse) {
    const seen = {};
    return function changed(key, value, target) {
      const before = seen[key];
      seen[key] = value;
      if (before !== undefined && before !== value && value === target) pulse();
    };
  }

  function storage() {
    try {
      return window.localStorage;
    } catch (e) {
      return null;
    }
  }

  if (typeof document !== "undefined") {
    document.addEventListener("click", (event) => {
      const el = event.target && event.target.closest && event.target.closest("button, a");
      if (isTappable(el)) vibrate(navigator, storage(), TICK);
    }, { capture: true, passive: true });
  }

  return {
    TICK,
    PULSE,
    isEnabled,
    setEnabled,
    vibrate,
    isTappable,
    pulseOnChange,
    // For pages: a key moment, and the Settings switch.
    pulse: () => vibrate(typeof navigator !== "undefined" ? navigator : null, storage(), PULSE),
    supported: () => typeof navigator !== "undefined" && typeof navigator.vibrate === "function",
    enabled: () => isEnabled(storage()),
    setOn: (on) => setEnabled(storage(), on),
  };
});
