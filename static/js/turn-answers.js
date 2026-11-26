// Truth or Dare answers (owner, 2026-11-26). The server checks the same
// rules (play.games.TruthOrDareGame).
//   Your truth: type an answer (sent once, no editing) or "Said it out loud".
//   Their truth: wait; a typed answer shows as soon as it's sent, and both
//   of you can react to it.
//   Drawing the next card is always allowed, but warns first while the
//   partner's truth is still unanswered.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.turnAnswers = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  function isTruth(state) {
    return Boolean(state.current && state.current.kind === "truth");
  }

  function truthPanel(state, partner) {
    const panel = { show: isTruth(state), form: false, answer: null, heading: "", status: "", canReact: false };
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

  function moveOnWarning(state, partner) {
    if (isTruth(state) && !state.drawn_by_you && !state.response) {
      return `${partner} hasn't answered their truth yet. Move on anyway?`;
    }
    return null;
  }

  return { truthPanel, moveOnWarning };
});
