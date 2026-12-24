// The new invitation link's buttons (couples/_send_invite.html): the phone's
// share sheet and Copy. WhatsApp is a plain link, so it works without this.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    const api = factory();
    api.wire(document, navigator, window);
  }
})(typeof self !== "undefined" ? self : this, function () {
  // Copy with the clipboard API, or by selecting the text where it's missing.
  async function copy(text, nav, doc, field) {
    try {
      await nav.clipboard.writeText(text);
      return true;
    } catch (e) {
      try {
        const range = doc.createRange();
        range.selectNodeContents(field);
        const selection = doc.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        return Boolean(doc.execCommand && doc.execCommand("copy"));
      } catch (e2) {
        return false;
      }
    }
  }

  // "Ada, I bet you can't…", or without a name as it is.
  function message(words, name) {
    name = (name || "").trim();
    return name ? `${name}, ${words}` : words;
  }

  // The link this device made, until it's used, cancelled or replaced.
  const KEPT = "meyou-invite";
  function remember(store, link) {
    try { store.setItem(KEPT, JSON.stringify(link)); } catch (e) { /* Storage blocked: it shows this once. */ }
  }
  function keep(store, id, url) {
    if (url) {
      remember(store, { id, url, sent: false });
      return { id, url, sent: false };
    }
    try {
      const link = JSON.parse(store.getItem(KEPT) || "null");
      if (link && link.id === id && link.url) return link;
      store.removeItem(KEPT);
    } catch (e) { /* Storage blocked, or not ours. */ }
    return null;
  }

  function wire(doc, nav, win) {
    let store = null;
    try { store = win.localStorage; } catch (e) { /* Blocked. */ }
    const box = doc.getElementById("invite-send");
    const field = doc.getElementById("invite-url");
    if (!box || !field) return;
    const around = doc.getElementById("invite-box");
    const kept = keep(store, around && around.dataset.invite, field.textContent.trim());
    if (!kept) return; // Made on another device: only that one can show it.
    const url = field.textContent = kept.url;
    if (around) around.hidden = false;
    const ticked = () => { for (const item of doc.querySelectorAll('[data-done-when="sent"]')) item.classList.add("done"); };
    const sent = () => { remember(store, { ...kept, sent: true }); ticked(); };
    if (kept.sent) ticked();
    // Their name, typed on the welcome page, goes into the message on this
    // device and nowhere else.
    const nameBox = doc.getElementById("dare-name");
    const whatsapp = doc.getElementById("invite-whatsapp");
    const text = () => message(box.dataset.message || "Come and play Me & You with me", nameBox ? nameBox.value : "");
    function renamed() {
      whatsapp.href = "https://wa.me/?text=" + encodeURIComponent(`${text()}: ${url}`);
      const who = doc.getElementById("dare-who");
      if (who) who.textContent = (nameBox && nameBox.value.trim()) || "them";
      const shown = doc.getElementById("dare-text");
      if (shown) shown.textContent = `\u201c${text()}\u201d`;
    }
    if (nameBox) nameBox.addEventListener("input", renamed);
    renamed();
    whatsapp.addEventListener("click", sent);
    const said = doc.getElementById("invite-sent");
    const share = doc.getElementById("invite-share");
    doc.getElementById("invite-copy").addEventListener("click", async () => {
      const copied = await copy(url, nav, doc, field);
      said.textContent = copied ? "Copied. Paste it in any chat." : "Press and hold the link to copy it.";
      if (copied) sent();
    });
    if (typeof nav.share === "function") {
      share.hidden = false;
      share.addEventListener("click", async () => {
        try {
          await nav.share({ title: "Me & You", text: `${text()}.`, url });
          sent();
        } catch (e) {
          // Closed the share sheet: nothing to say.
        }
      });
    }
  }

  return { copy, keep, message, wire };
});
