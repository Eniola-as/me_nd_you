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

  function wire(doc, nav) {
    const box = doc.getElementById("invite-send");
    const field = doc.getElementById("invite-url");
    if (!box || !field) return;
    const url = field.textContent.trim();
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
          await nav.share({ title: "Me & You", text: "Come and play Me & You with me.", url });
        } catch (e) {
          // Closed the share sheet: nothing to say.
        }
      });
    }
  }

  return { copy, wire };
});
