// How the chat looks (owner, 2026-12-24: like a phone's own chat), as plain
// steps the widget draws from: which messages sit together, when a time
// goes between them, which are only emoji, and where the chat fits while
// the phone's keyboard is up.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.meYouChatView = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const GAP_MS = 60 * 60 * 1000; // This long without a message: show the time.
  const KEYBOARD_MIN = 80; // Less than this hidden is a browser bar, not a keyboard.
  const DAY_MS = 24 * 60 * 60 * 1000;

  function startOfDay(date) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate());
  }

  // "Today 7:42 PM", "Yesterday 7:42 PM", "Mon 7:42 PM", "15 Oct 8:42 AM".
  function whenLabel(date, now = new Date(), locale = undefined) {
    const time = date.toLocaleTimeString(locale, { hour: "numeric", minute: "2-digit" });
    const days = Math.round((startOfDay(now) - startOfDay(date)) / DAY_MS);
    if (days <= 0) return `Today ${time}`;
    if (days === 1) return `Yesterday ${time}`;
    if (days < 7) return `${date.toLocaleDateString(locale, { weekday: "short" })} ${time}`;
    const parts = { day: "numeric", month: "short" };
    if (date.getFullYear() !== now.getFullYear()) parts.year = "numeric";
    return `${date.toLocaleDateString(locale, parts)} ${time}`;
  }

  // For each message: does it start or end a run by one person, and does a
  // time go above it? A reply starts a run of its own, because its quote
  // sits above it. Messages still being sent have no time yet.
  function layout(items, now = new Date(), locale = undefined) {
    const breaks = items.map((item, i) => {
      if (!item.sentAt) return null;
      const at = new Date(item.sentAt);
      const before = items[i - 1] && items[i - 1].sentAt ? new Date(items[i - 1].sentAt) : null;
      if (before && at - before < GAP_MS && +startOfDay(at) === +startOfDay(before)) return null;
      return whenLabel(at, now, locale);
    });
    const starts = items.map((item, i) => i === 0 || breaks[i] !== null || Boolean(item.replyTo)
      || items[i - 1].mine !== item.mine);
    return items.map((item, i) => ({
      when: breaks[i],
      first: starts[i],
      last: i === items.length - 1 || starts[i + 1],
    }));
  }

  // One to three emoji and nothing else: shown big, with no bubble.
  function isBigEmoji(text) {
    const plain = String(text || "").replace(/\s/g, "");
    if (!plain || plain.length > 40) return false;
    const pieces = typeof Intl !== "undefined" && Intl.Segmenter
      ? [...new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(plain)].map((s) => s.segment)
      : [...plain];
    return pieces.length <= 3
      && pieces.every((p) => /\p{Extended_Pictographic}|\p{Regional_Indicator}{2}/u.test(p) && !/^[\d#*©®™]/u.test(p));
  }

  // Where the chat goes while typing on a phone. The keyboard covers the
  // page without resizing it, and iPhones also push the page up, which used
  // to take the name off the top of the screen. So the chat fills exactly
  // the part you can see. Null when there's no keyboard (some iPhones keep
  // reporting the old place after it closes, so only trust it while typing).
  function fit({ page, height, top, scale = 1, typing }) {
    if (!typing || scale > 1.01 || page - height < KEYBOARD_MIN) return null;
    return { top: Math.max(0, Math.round(top)), height: Math.round(height) };
  }

  // The page's height with no keyboard: the tallest seen at this width, so
  // turning the phone starts again.
  function tallest() {
    let width = null;
    let height = 0;
    return (nowWidth, nowHeight) => {
      if (nowWidth !== width) {
        width = nowWidth;
        height = 0;
      }
      height = Math.max(height, nowHeight);
      return height;
    };
  }

  // The phone or computer is set to reduce motion.
  function wantsCalm(win) {
    return Boolean(win.matchMedia && win.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  // The letter in the round picture beside a name.
  function initial(name) {
    const first = [...String(name || "").trim()][0];
    return first ? first.toUpperCase() : "?";
  }

  return { whenLabel, layout, isBigEmoji, fit, tallest, wantsCalm, initial };
});
