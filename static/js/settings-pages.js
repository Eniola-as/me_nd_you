// Settings (accounts/settings.html): a row that opens takes the whole page.
// The rows are plain <details>, so all this adds is what a page has: the
// phone's Back button closes it, a link to a setting opens it, one is open
// at a time, and closing it puts you back where you were.
(function () {
  function start(doc, win) {
    const rows = [...doc.querySelectorAll(".rows details")];
    let left = 0; // Where the list was scrolled to.
    let quiet = false; // While Back is closing one.

    const holding = (id) => {
      const target = id && doc.getElementById(id);
      return target ? target.closest(".rows details") : null;
    };

    for (const row of rows) {
      // Before it opens the page is still the list: remember the place.
      row.querySelector("summary").addEventListener("click", () => {
        if (!row.open) left = win.scrollY;
      });
      row.addEventListener("toggle", () => {
        if (row.open) {
          for (const other of rows) if (other !== row) other.open = false;
          if (!(win.history.state && win.history.state.setting)) win.history.pushState({ setting: true }, "");
          win.scrollTo(0, 0);
        } else if (!rows.some((other) => other.open)) {
          if (!quiet && win.history.state && win.history.state.setting) win.history.back();
          quiet = false;
          win.scrollTo(0, left);
        }
      });
    }

    win.addEventListener("popstate", () => {
      const open = rows.find((row) => row.open);
      if (!open) return;
      quiet = true;
      open.open = false;
    });

    const asked = holding(win.location.hash.slice(1));
    if (asked) asked.open = true;
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { start };
  else start(document, window);
})();
