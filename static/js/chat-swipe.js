// Swipe right to reply (owner, 2026-11-27), as pure steps the chat widget
// feeds pointer positions into. Up and down stays the browser's scroll:
// a swipe only counts when the first LOCK px of movement is mostly
// sideways and to the right. The message slides up to MAX px; past CATCH
// it catches (once, for a short vibration), and letting go replies.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.meYouSwipe = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const LOCK = 10;
  const CATCH = 56;
  const MAX = 64;
  const IDLE = { active: false, offset: 0, caught: false, justCaught: false };

  function createSwipe() {
    let origin = null;
    let mode = null; // null until decided, then "swipe" or "scroll".
    let caught = false;

    return {
      start(x, y) {
        origin = { x, y };
        mode = null;
        caught = false;
      },
      move(x, y) {
        if (!origin || mode === "scroll") return { ...IDLE };
        const dx = x - origin.x;
        const dy = y - origin.y;
        if (mode === null) {
          if (Math.max(Math.abs(dx), Math.abs(dy)) < LOCK) return { ...IDLE };
          mode = dx > 0 && Math.abs(dx) > Math.abs(dy) ? "swipe" : "scroll";
          if (mode === "scroll") return { ...IDLE };
        }
        const offset = Math.max(0, Math.min(dx, MAX));
        const wasCaught = caught;
        caught = offset >= CATCH;
        return { active: true, offset, caught, justCaught: caught && !wasCaught };
      },
      // True when letting go should start a reply.
      end() {
        const reply = mode === "swipe" && caught;
        origin = null;
        mode = null;
        caught = false;
        return reply;
      },
    };
  }

  // Swipe left, anywhere: the whole list slides to show when each message was
  // sent, and slides back on letting go (owner, 2026-12-24).
  const PEEK = 72;

  function createPeek() {
    let origin = null;
    let mode = null; // null until decided, then "peek" or "other".

    return {
      start(x, y) {
        origin = { x, y };
        mode = null;
      },
      // How far the list slides: 0 down to -PEEK.
      move(x, y) {
        if (!origin || mode === "other") return 0;
        const dx = x - origin.x;
        const dy = y - origin.y;
        if (mode === null) {
          if (Math.max(Math.abs(dx), Math.abs(dy)) < LOCK) return 0;
          mode = dx < 0 && Math.abs(dx) > Math.abs(dy) ? "peek" : "other";
          if (mode === "other") return 0;
        }
        return Math.max(-PEEK, Math.min(0, dx));
      },
      end() {
        origin = null;
        mode = null;
      },
    };
  }

  return { LOCK, CATCH, MAX, PEEK, createSwipe, createPeek };
});
