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

  function wire(doc, nav) {
    const box = doc.getElementById("invite-send");
    const field = doc.getElementById("invite-url");
    if (!box || !field) return;
    const url = field.textContent.trim();
    // Their name, typed on the welcome page, goes into the message on this
    // device and nowhere else.
    const nameBox = doc.getElementById("dare-name");
    const whatsapp = doc.getElementById("invite-whatsapp");
    const text = () => message(box.dataset.message || "Come and play Me & You with me", nameBox ? nameBox.value : "");
    function renamed() {
      whatsapp.href = "https://wa.me/?text=" + encodeURIComponent(`${text()}: ${url}`);
      const who = doc.getElementById("dare-who");
      if (who) who.textContent = nameBox.value.trim() || "them";
      const shown = doc.getElementById("dare-text");
      if (shown) shown.textContent = `\u201c${text()}\u201d`;
    }
    if (nameBox) {
      nameBox.addEventListener("input", renamed);
      renamed();
    }
    const said = doc.getElementById("invite-sent");
    const share = doc.getElementById("invite-share");
    doc.getElementById("invite-copy").addEventListener("click", async () => {
      said.textContent = (await copy(url, nav, doc, field))
        ? "Copied. Paste it in any chat." : "Press and hold the link to copy it.";
    });
    if (typeof nav.share === "function") {
      share.hidden = false;
      share.addEventListener("click", async () => {
        try {
          await nav.share({ title: "Me & You", text: `${text()}.`, url });
        } catch (e) {
          // Closed the share sheet: nothing to say.
        }
      });
    }
  }

  return { copy, message, wire };
});
