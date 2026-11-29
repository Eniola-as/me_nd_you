// Database reset notice (owner, 2026-11-29). Only browsers the pre-reset
// app left something in see it: one of its localStorage keys, or (checked by
// the server, because the cookie is HttpOnly) a session cookie the new
// database doesn't know. The answer is worked out once, on the first page
// after this change, and kept, so keys this app sets later never turn the
// notice on for someone who arrived new.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.meYouResetNotice = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const DECISION_KEY = "me-and-you-database-reset-notice-v1";
  // Set by the pre-reset app: the space tour, the play-page guide, and the
  // Vibration switch in Settings.
  const OLD_KEYS = ["meYouTourSeen-v1", "hasSeenGuide", "meyou-vibration"];

  function shouldShow(storage, oldSession) {
    try {
      const decided = storage.getItem(DECISION_KEY);
      if (decided === "dismissed" || decided === "new") return false;
      if (decided === "returning") return true;
      const returning = Boolean(oldSession) || OLD_KEYS.some((key) => storage.getItem(key) !== null);
      storage.setItem(DECISION_KEY, returning ? "returning" : "new");
      return returning;
    } catch (_) {
      return Boolean(oldSession);
    }
  }

  function dismiss(storage) {
    try {
      storage.setItem(DECISION_KEY, "dismissed");
    } catch (_) {}
  }

  return { DECISION_KEY, OLD_KEYS, shouldShow, dismiss };
});
