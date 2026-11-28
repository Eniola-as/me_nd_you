// Emoji Decoder (owner, 2026-11-28). The server decides everything
// (play.games.emoji_race): this only turns the state it sends into what the
// page shows. The answer arrives only once a puzzle is over; a hint only
// for the player who asked.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.emojiRace = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const DIFFICULTY = { easy: "Easy", medium: "Medium", hard: "Hard" };

  function tries(n) {
    return `${n} ${n === 1 ? "try" : "tries"} left`;
  }

  function score(state, partner) {
    return `You ${state.my_score} · ${partner} ${state.partner_score}`;
  }

  // What the panel shows for this state. `partner`: the other player's name.
  function panel(state, partner) {
    const view = {
      banner: "", kind: "", emoji: "", form: false, triesLeft: "", partnerStatus: "", hint: null,
      hintButton: null, giveUp: false, outcome: "", next: false, rematch: false, results: [], winner: "",
    };
    if (!state) return view;
    if (state.phase === "finished") {
      view.banner = `Round ${state.round} done · ${score(state, partner)}`;
      view.results = (state.results || []).map((r) => {
        const who = r.winner === "you" ? `You (+${r.points})` : r.winner === "partner" ? `${partner} (+${r.points})`
          : "Nobody";
        return `${r.emoji} ${r.answer}: ${who}`;
      });
      view.winner = state.my_score > state.partner_score ? "You win!"
        : state.my_score < state.partner_score ? `${partner} wins!` : "It's a draw!";
      view.rematch = true;
      return view;
    }
    const current = state.current;
    if (!current) return view;
    view.banner = `Round ${state.round} · Puzzle ${state.number} of ${state.total} · ${score(state, partner)}`;
    view.kind = `${current.category} · ${DIFFICULTY[current.difficulty] || current.difficulty} · ${state.points} points`;
    view.emoji = current.emoji;
    if (state.phase === "over") {
      const o = state.outcome;
      view.outcome = o.winner === "you" ? `You got it: ${o.answer} (+${o.points})`
        : o.winner === "partner" ? `${partner} got it: ${o.answer} (+${o.points})`
        : `Nobody got it. It was: ${o.answer}`;
      view.next = true;
      return view;
    }
    const out = state.gave_up || state.tries_left <= 0;
    view.form = !out;
    view.giveUp = !out;
    view.triesLeft = state.gave_up ? "You gave up on this one." : out ? "You're out of tries." : tries(state.tries_left);
    view.partnerStatus = state.partner_gave_up ? `${partner} gave up.`
      : state.partner_tries_left <= 0 ? `${partner} is out of tries.` : `${partner}: ${tries(state.partner_tries_left)}`;
    view.hint = state.hint;
    if (!out && state.hint === null) {
      view.hintButton = `Hint (costs ${state.hint_cost} ${state.hint_cost === 1 ? "point" : "points"})`;
    }
    return view;
  }

  // A guess that came back "stale" (the other player acted at the same
  // moment) is sent again if the same puzzle is still being guessed; the
  // server then decides who was first.
  function resendStale(pending, state) {
    return Boolean(pending && pending.stale && state && state.phase === "guessing" && state.current
      && state.current.key === pending.card);
  }

  return { panel, resendStale };
});
