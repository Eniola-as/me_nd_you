// The page a shared link opens (play/shared.html): answer, pick or guess right
// there. An answer or a pick never leaves this page; a guess is only checked.
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else factory().run(window);
})(typeof self !== "undefined" ? self : this, function () {
  function after(tries, used, result, text) {
    if (result.right) return { over: true, say: used === 1 ? `Got it in one! ${result.answer}.` : `You got it! ${result.answer}.` };
    if (used >= tries) return { over: true, say: `It was ${result.answer}.` };
    const left = tries - used;
    return { over: false, say: `Not \u201c${text}\u201d. ${left} ${left === 1 ? "try" : "tries"} left.` };
  }

  function run(win) {
    const doc = win.document;
    const box = doc.getElementById("shared");
    if (!box) return;
    const said = doc.getElementById("shared-said");
    const form = doc.getElementById("shared-form");
    const strokes = doc.getElementById("shared-strokes");
    if (strokes && win.sketch) win.sketch.play(doc.getElementById("shared-paper"), JSON.parse(strokes.textContent), win);
    const next = () => { // Answered: now the way in is the thing to press.
      doc.getElementById("shared-go").classList.remove("secondary");
      const at = doc.getElementById("shared-next"); if (at.scrollIntoView) at.scrollIntoView({ block: "nearest", behavior: "smooth" });
    };

    const options = [...box.querySelectorAll(".shared-picks button")];
    options.forEach((button) => button.addEventListener("click", () => {
      options.forEach((each) => each.setAttribute("aria-pressed", String(each === button)));
      said.textContent = "Locked. Would your person pick the same?";
      next();
    }));
    if (!form) return;
    const input = doc.getElementById("shared-answer");
    let used = 0;
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = input.value.trim();
      if (!text) return;
      if (box.dataset.kind !== "guess") {
        said.textContent = `Locked: \u201c${text}\u201d. Now see what your person says.`;
        form.hidden = true;
        next();
        return;
      }
      const tries = Number(box.dataset.tries);
      const send = form.querySelector("button");
      send.disabled = true;
      const cookie = (doc.cookie.match(/(?:^|; )csrftoken=([^;]+)/) || [])[1] || "";
      const response = await win.fetch(box.dataset.guess, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": cookie },
        body: new win.URLSearchParams({ text, last: used + 1 >= tries ? "1" : "" }) }).catch(() => null);
      const result = response && await response.json().catch(() => null);
      send.disabled = false;
      if (!result || !response.ok) {
        said.textContent = (result && result.detail) || "That didn't go through. Try again.";
        return;
      }
      used += 1;
      const now = after(tries, used, result, text);
      said.textContent = now.say;
      input.value = "";
      if (now.over) {
        form.hidden = true;
        next();
      } else input.focus();
    });
  }

  return { run, after };
});
