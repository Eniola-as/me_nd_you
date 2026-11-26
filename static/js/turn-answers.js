// Truth or Dare and Challenges (owner, 2026-11-26). The server checks the
// same rules (play.games.TruthOrDareGame, ChallengeTurnsGame, DoneFlow).
//   Your truth: type an answer (sent once, no editing) or "Said it out loud".
//   Their truth: wait; a typed answer shows as soon as it's sent, and both
//   of you can react to it.
//   Your dare or challenge: tap Done; your partner says "Yes, they did it"
//   or "Not yet" (then it's back to you).
//   Drawing the next card is always allowed, but warns first while the
//   partner's card is unfinished.
//   Mixed: each card plays its own mode's way; a truth, dare or challenge
//   says whose it is.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.turnAnswers = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  // From stored data, never the text (game.card_types on the server).
  function cardType(card) {
    if (!card) return null;
    if (["truth", "dare", "challenge"].includes(card.kind)) return card.kind;
    return card.mode === "challenge" ? "challenge" : null;
  }

  function truthPanel(state, partner) {
    const panel = { show: cardType(state.current) === "truth", form: false, answer: null, heading: "", status: "",
      canReact: false };
    if (!panel.show) return panel;
    const response = state.response;
    if (!response) {
      panel.form = Boolean(state.drawn_by_you);
      panel.status = state.drawn_by_you ? "" : `Waiting for ${partner} to answer.`;
    } else if (response.aloud) {
      panel.status = response.by_you ? "You said it out loud." : `${partner} said it out loud.`;
    } else {
      panel.answer = response.text;
      panel.heading = response.by_you ? "Your answer" : `${partner}'s answer`;
      panel.canReact = true;
    }
    return panel;
  }

  function isDoable(card) {
    return ["dare", "challenge"].includes(cardType(card));
  }

  // done: show the Done button; confirm: show "Yes, they did it" and "Not yet".
  function donePanel(state, partner) {
    const panel = { show: isDoable(state.current), done: false, confirm: false, status: "" };
    if (!panel.show) return panel;
    const done = state.done || null;
    if (state.drawn_by_you) {
      panel.done = done === null || done === "not_yet";
      panel.status = {
        not_yet: `${partner} says not yet.`,
        claimed: `Waiting for ${partner} to confirm.`,
        confirmed: `${partner} confirmed you did it.`,
      }[done] || "";
    } else {
      panel.confirm = done === "claimed";
      panel.status = {
        claimed: `${partner} says they did it.`,
        not_yet: `You said not yet. Waiting for ${partner}.`,
        confirmed: "You confirmed it.",
      }[done] || `Waiting for ${partner} to do it.`;
    }
    return panel;
  }

  function moveOnWarning(state, partner) {
    if (!state.current || state.drawn_by_you) return null;
    const type = cardType(state.current);
    if (type === "truth" && !state.response) {
      return `${partner} hasn't answered their truth yet. Move on anyway?`;
    }
    if (isDoable(state.current) && state.done === "claimed") {
      return `${partner} says they did it and is waiting for you to confirm. Move on anyway?`;
    }
    if (isDoable(state.current) && state.done !== "confirmed") {
      return `${partner} hasn't finished their ${type} yet. Move on anyway?`;
    }
    return null;
  }

  // Mixed: "Your truth", "<name>'s dare"; nothing on a card for both of you.
  function turnLabel(state, partner) {
    if (!state.current || state.for_both) return null;
    return `${state.drawn_by_you ? "Your" : `${partner}'s`} ${state.type}`;
  }

  return { truthPanel, donePanel, moveOnWarning, turnLabel };
});
