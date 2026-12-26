// "Send it to a friend" and "Nudge them": a sheet with the link's picture as a
// chat will show it, then WhatsApp, the phone's own share sheet or Copy
// (play.link_views.make_link). A drawing of yours goes to a link only after
// you've read who can see it and pressed the button.
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else window.shareLink = factory();
})(typeof self !== "undefined" ? self : this, function () {
  const whatsapp = (text, url) => `https://wa.me/?text=${encodeURIComponent(`${text} ${url}`)}`;

  // `what` is {mode, nudge, partner, drawing}: `drawing` when it's this player's own.
  function open(win, what) {
    const doc = win.document;
    const make = (tag, props = {}, ...inside) => {
      const node = Object.assign(doc.createElement(tag), props);
      node.append(...inside);
      return node;
    };
    const body = make("div", { id: "share-link-body" });
    const title = make("h2", { textContent: what.nudge ? `Nudge ${what.partner || "them"}` : what.drawing ? "Let a friend guess your drawing" : "Send a friend one to try" });
    const close = make("button", { type: "button", className: "sheet-row", textContent: "Close" });
    const sheet = make("dialog", { id: "share-link", className: "sheet" }, title, body, close);
    sheet.setAttribute("aria-label", title.textContent);
    close.addEventListener("click", () => sheet.close());
    sheet.addEventListener("close", () => sheet.remove());

    function ready({ url, text, picture }) {
      const said = make("p", { className: "share-note" });
      said.setAttribute("role", "status");
      const send = make("a", { className: "share-main", href: whatsapp(text, url), target: "_blank", rel: "noopener noreferrer", textContent: "Send on WhatsApp" });
      const copy = make("button", { type: "button", textContent: "Copy the link" });
      copy.addEventListener("click", async () => {
        const done = await win.navigator.clipboard.writeText(`${text} ${url}`).then(() => true, () => false);
        said.textContent = done ? "Copied." : url;
      });
      const more = win.navigator.share ? make("button", { type: "button", textContent: "Share another way" }) : null;
      if (more) more.addEventListener("click", () => win.navigator.share({ text, url }).catch(() => {}));
      body.replaceChildren(make("img", { src: picture, alt: "", width: 1200, height: 630, className: "share-picture" }),
        make("p", { className: "share-words", textContent: text }),
        send, make("div", { className: "share-two" }, ...[more, copy].filter(Boolean)), said);
    }

    async function ask() {
      body.replaceChildren(make("p", { className: "share-note", textContent: "Making the link\u2026" }));
      const cookie = (doc.cookie.match(/(?:^|; )csrftoken=([^;]+)/) || [])[1] || "";
      const api = doc.getElementById("mode-space").dataset.spaceApi;
      const response = await win.fetch(`${api}share/`, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": cookie },
        body: new win.URLSearchParams({ mode: what.mode, nudge: what.nudge ? "1" : "" }) }).catch(() => null);
      const made = response && await response.json().catch(() => null);
      if (response && response.ok && made) return ready(made);
      const again = make("button", { type: "button", textContent: "Try again" });
      again.addEventListener("click", ask);
      body.replaceChildren(make("p", { className: "share-note", textContent: (made && made.detail) || "You're offline. Nothing was made." }), again);
      return null;
    }

    doc.body.append(sheet);
    if (what.drawing) {
      const go = make("button", { type: "button", id: "share-drawing-yes", className: "share-main", textContent: "Make the link" });
      go.addEventListener("click", ask);
      body.append(make("p", { className: "share-note", textContent: "Anyone with the link can see your drawing and guess, for 30 days. Your name isn't on it. You can take it down any time by opening the link yourself." }), go);
    } else ask();
    sheet.showModal();
    return sheet;
  }

  return { open, whatsapp };
});
