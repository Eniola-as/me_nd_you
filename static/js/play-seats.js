// The two people under the card, on every game's page (owner, 2026-12-24):
// who is doing what, or their points. Worked out from the room's state alone.
// And what the "next" button is: the main button once a card is settled, or a
// quiet way to skip it before.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.playSeats = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const seat = (line, tone = "") => ({ line, tone }); // tone: "now" (theirs to do), "done" or "".
  const points = (n) => `${n} point${n === 1 ? "" : "s"}`;

  // Both answer, or both pick, the same card.
  function both(words, mine, partners, revealed) {
    if (revealed) return { you: seat(words.done, "done"), partner: seat(words.done, "done") };
    return { you: mine ? seat(words.done, "done") : seat(words.todo, "now"),
      partner: partners ? seat(words.has, "done") : seat("Not yet") };
  }

  // Truth or Dare, Challenges, and Mixed's cards for one of you.
  function open(state) {
    if (!state.current || state.done === "confirmed") return false;
    return !state.response; // An answered truth is settled too.
  }

  function turns(state) {
    const waiting = seat("Waiting");
    if (open(state)) {
      const claimed = state.done === "claimed";
      const mine = claimed ? !state.drawn_by_you : state.drawn_by_you; // Then it's the other's to confirm.
      const truth = state.current.kind === "truth" || state.type === "truth";
      const doing = seat(claimed ? "To confirm" : truth ? "Answering" : "Doing it", "now");
      return mine ? { you: doing, partner: waiting } : { you: waiting, partner: doing };
    }
    if (state.finished || state.your_turn === undefined) return { you: seat("Ready"), partner: seat("Ready") };
    return state.your_turn ? { you: seat("Your turn", "now"), partner: waiting }
      : { you: waiting, partner: seat("Their turn", "now") };
  }

  // kind: "question", "would", "turns" or "points" (Emoji Decoder, Who Knows Who Best).
  function seats(kind, state) {
    if (kind === "question") {
      return both({ done: "Answered", has: "Has answered", todo: "Your turn to answer" },
        state.my_answer, state.partner_answered, state.phase === "revealed");
    }
    if (kind === "would") {
      return both({ done: "Picked", has: "Has picked", todo: "Your turn to pick" },
        state.my_pick, state.partner_picked, state.phase === "revealed");
    }
    if (kind === "points") return { you: seat(points(state.my_score || 0)), partner: seat(points(state.partner_score || 0)) };
    return turns(state);
  }

  // { label, main, restart }: main once there's nothing left to do on this card.
  function next(kind, state) {
    const last = state.finished && !(kind === "turns" && open(state)); // The last card may still be open.
    if (last) return { label: "Start again", main: true, restart: true };
    const settled = !state.current || (kind === "turns" ? !open(state) : state.phase === "revealed");
    return { label: settled ? "Next card" : "Skip this card", main: settled, restart: false };
  }

  // Puts them on the page, on both kinds of game page.
  function draw(doc, { you, partner }, name) {
    doc.getElementById("seat-partner-name").textContent = name;
    doc.getElementById("seat-partner-letter").textContent = [...name][0].toUpperCase();
    for (const [id, who] of [["you", you], ["partner", partner]]) {
      doc.getElementById(`seat-${id}`).className = `seat${who.tone ? ` is-${who.tone}` : ""}`;
      doc.getElementById(`seat-${id}-line`).textContent = who.line;
    }
    doc.getElementById("seats").hidden = false;
  }

  return { seats, next, draw, points, open };
});
