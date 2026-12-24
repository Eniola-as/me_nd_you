// The three steps every game shows the first time it's opened on this device
// (owner, 2026-12-24; the words are play/howto.py's), and under its ⋯ menu.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.howTo = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const KEY = "meyou-how-to-play-";

  function seen(storage, mode) {
    try {
      return Boolean(storage) && storage.getItem(KEY + mode) === "seen";
    } catch (e) {
      return false; // Can't tell: show it.
    }
  }

  function mark(storage, mode) {
    try {
      if (storage) storage.setItem(KEY + mode, "seen");
    } catch (e) {
      // Not remembered on this device: it may show again.
    }
  }

  // Opens the dialog now if this is the first time; returns what opens it again.
  function setUp(doc, mode, storage) {
    const dialog = doc.getElementById("guide-modal");
    const open = () => { if (!dialog.open) dialog.showModal(); };
    doc.getElementById("guide-ok").addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => mark(storage, mode)); // However it's closed.
    if (!seen(storage, mode)) open();
    return open;
  }

  return { seen, mark, setUp };
});
