// Replying to a chat message (owner, 2026-11-27): what a quote and the
// "Replying to" bar say. The server sends each quote as
// { id, fromYou, preview } or, once the message is deleted, { id, gone }.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.meYouReply = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const GONE = "Message no longer available";

  function quoteText(replyTo, partner) {
    if (replyTo.gone) return GONE;
    return `${replyTo.fromYou ? "You" : partner || "Your partner"}: ${replyTo.preview}`;
  }

  function replyBarLabel(replyingTo, partner) {
    return replyingTo.mine ? "Replying to yourself" : `Replying to ${partner || "your partner"}`;
  }

  return { GONE, quoteText, replyBarLabel };
});
