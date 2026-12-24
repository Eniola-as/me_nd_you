// Who Knows Who Best (docs/WHO_KNOWS_PLAN.md), in Race or Team up. The server
// decides everything (play.games.who_knows): this only turns the state it
// sends into what the page shows, and builds a submission from taps. The
// other player's picks arrive only at a question's reveal. The screens every
// Race / Team up game shares come from play-style-screens.js; this adds the
// question screen, the reveal and this game's words.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.whoKnows = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const screens = typeof module === "object" && module.exports
    ? require("./play-style-screens.js") : self.playStyleScreens;
  const DIFFICULTY = { easy: "Easy", medium: "Medium", hard: "Hard" };
  const STYLES = screens.STYLES;
  // The start screen's cards, in this game's words.
  const ABOUT = {
    race: "Play against each other. A right guess scores for whoever guessed.",
    team: "Play together. Every right guess adds up. Beat your best round.",
  };
  const NOUN = ["question", "questions"];

  function plural(n, one, many) {
    return `${n} ${n === 1 ? one : many}`;
  }

  function label(options, id) {
    const option = (options || []).find((o) => o.id === id);
    return option ? option.text : "";
  }

  function pointsLine(o, partner, team) {
    if ("my_hearts" in o) { // The bet round: points and hearts together.
      const bet = (n) => (n ? screens.hearts(n) : "no hearts");
      if (team) return `Team ${screens.signed(o.my_change + o.partner_change)} · You ${bet(o.my_hearts)} · ${partner} ${bet(o.partner_hearts)}`;
      return `You ${screens.signed(o.my_change)} (${bet(o.my_hearts)} on it) · ${partner} ${screens.signed(o.partner_change)} (${bet(o.partner_hearts)} on it)`;
    }
    return team ? `Team +${o.team_points}` : `You +${o.my_points} · ${partner} +${o.partner_points}`;
  }

  // What was picked, in one short line, for "Last one" and the round's list:
  // whoever wasn't there for the reveal still sees the answers.
  function answersLine(o, partner) {
    const pick = (id) => label(o.options, id);
    if (o.daily) {
      if (!o.answer_text) return "";
      return o.subject === "you" ? `You said ${o.answer_text}, ${partner} guessed ${o.guess_text}`
        : `${partner} said ${o.answer_text}, you guessed ${o.guess_text}`;
    }
    if (o.round === "about") {
      if (o.answer == null) return ""; // Forgotten: the couple switched games.
      const same = o.answer === o.guess;
      return o.subject === "you" ? `You said ${pick(o.answer)}, ${partner} guessed ${same ? "it" : pick(o.guess)}`
        : `${partner} said ${pick(o.answer)}, you guessed ${same ? "it" : pick(o.guess)}`;
    }
    if (o.round === "predict") {
      if (o.my_answer == null) return "";
      return `${partner} said ${pick(o.partner_answer)}, you said ${pick(o.my_answer)}`;
    }
    if (!o.partner_order) return "";
    return `${partner} put ${pick(o.partner_order[0])} first, you put ${pick(o.my_order[0])} first`;
  }

  // "How sure?" (round 3, the bet round): 1 to 3 of your hearts on this
  // guess, or none if nothing is picked. More than you have left can't be picked.
  function heartsStep(state) {
    const left = state.hearts_left || 0;
    const options = [];
    for (let n = 1; n <= (state.hearts_most || 3); n += 1) {
      options.push({ id: n, text: `${screens.hearts(n)} ${(state.hearts_labels || {})[n] || ""}`.trim(),
        disabled: n > left });
    }
    return { name: "hearts", kind: "hearts", label: `How sure? ♥ ${left} left`, options, optional: true };
  }

  // What to tap on the question screen: one step for a spotlight question,
  // two (yours, then your guess of theirs) when you both answer.
  function stepsFor(state, partner) {
    const c = state.current;
    const options = c.options;
    if (c.daily) { // A saved Daily answer: the other types a guess; the person it's about waits.
      return c.role === "subject" ? [] : [{ name: "text", kind: "text", label: `What did ${partner} answer?`, options: [] }];
    }
    if (state.round_type === "about") {
      return c.role === "subject" ? [{ name: "answer", label: `Your answer. ${partner} guesses it.`, options }]
        : [{ name: "guess", label: `What would ${partner} pick?`, options }];
    }
    if (state.round_type === "rank") {
      return [{ name: "order", label: "Your order: tap them 1st to 4th", options },
        { name: "prediction", label: `${partner}'s order, as you think: tap them 1st to 4th`, options }];
    }
    const steps = [{ name: "answer", label: "Your answer", options },
      { name: "prediction", label: `What would ${partner} pick?`, options }];
    return state.bet_round ? [...steps, heartsStep(state)] : steps;
  }

  // A Daily-answer question's card: the saved answer, then the typed guess
  // in quotes. `right` is null while the person it's about hasn't said.
  function typedCard(subject, answer, guess, right, partner) {
    const you = subject === "you";
    return { heading: `${you ? "Your" : `${partner}'s`} answer`, rows: [{ text: answer || "" }],
      note: `${you ? `${partner} guessed` : "You guessed"} “${guess || ""}”`, right,
      guess: { who: you ? `${partner} guessed` : "You guessed", text: guess || "" } };
  }

  // The reveal as cards, one per person: whose answer (or order) it is,
  // listed down the page, and how the other's guess did. Rank It marks each
  // place against the guess and says what was guessed where it differs.
  function revealCards(o, partner) {
    const options = o.options;
    const whose = (subject) => (subject === "you" ? "Your" : `${partner}'s`);
    const guessed = (subject) => (subject === "you" ? `${partner} guessed` : "You guessed");
    const pick = (subject, answer, guess, right) => ({
      heading: `${whose(subject)} answer`, rows: [{ text: label(options, answer) }],
      note: `${guessed(subject)} ${label(options, guess)}`, right: Boolean(right),
    });
    if (o.daily) return [typedCard(o.subject, o.answer_text, o.guess_text, Boolean(o.right), partner)];
    if (o.round === "about") {
      return [{ ...pick(o.subject, o.answer, o.guess, o.right), guess: { who: guessed(o.subject), text: label(options, o.guess) } }];
    }
    if (o.round === "predict") {
      return [pick("partner", o.partner_answer, o.my_prediction, o.my_right),
        pick("you", o.my_answer, o.partner_prediction, o.partner_right)];
    }
    const order = (subject, actual, guess, exact) => {
      const rows = (actual || []).map((id, i) => {
        const row = { text: `${i + 1}. ${label(options, id)}`, right: (guess || [])[i] === id };
        if (!row.right) row.miss = `${subject === "you" ? partner : "You"} said ${label(options, (guess || [])[i])}`;
        return row;
      });
      const placed = rows.filter((r) => r.right).length;
      const who = subject === "you" ? partner : "You";
      return { heading: `${whose(subject)} order`, rows, right: Boolean(exact),
        note: exact ? `${who} guessed it exactly. Spot on!` : `${who} got ${placed} of ${rows.length} in the right place` };
    };
    return [order("partner", o.partner_order, o.my_prediction, o.my_exact),
      order("you", o.my_order, o.partner_prediction, o.partner_exact)];
  }

  // Once you've sent yours, the round's next question is yours to carry on
  // with ("ahead"): the page then faces that one instead of waiting.
  function facing(state) {
    if (state.phase !== "answering" || !state.ahead) return state;
    return { ...state, current: state.ahead.current, number: state.ahead.number, mine: null, partner_done: false,
      previous: null, carrying_on: true };
  }

  // One answer and one guess at it: two small cards, side by side, the guess
  // with how it did. Anything else (two answers, an order) stays as it is.
  function sideBySide(cards) {
    const [card] = cards;
    if (cards.length !== 1 || !card.guess) return cards;
    return [{ heading: card.guess.who, rows: [{ text: card.guess.text }], right: card.right,
      note: card.right === null ? "" : card.right ? "Right" : "Not this time" },
    { heading: card.heading, rows: card.rows, right: null, note: "" }];
  }

  // What the page shows for one state. `names`: {partner}; `best`: the
  // space's best Team up round (or null); `shelf`: the start screen's shelf.
  function panel(state, names = {}, best = null, shelf = null) {
    state = facing(state);
    const partner = names.partner || "Your partner";
    const team = state.style === "team";
    const view = {
      screen: screens.screenFor(state), team, notice: "", start: null, shelf: null, where: "", scores: "",
      best: "", bar: "", question: null, spotlight: "", steps: [], rank: false, sent: false, picks: null,
      waiting: "", previous: "", reveal: null, end: null, judge: null,
    };
    if (state.style_notice) view.notice = `${partner} switched to ${STYLES[state.style_notice.style].label}.`;
    if (state.phase === "choosing") {
      view.start = screens.choiceView(state, names, ABOUT);
      view.shelf = screens.shelfView(shelf, names, NOUN);
      return view;
    }
    view.where = `Round ${state.round} of ${state.rounds} · ${state.round_name} · ${state.number}/${state.total}`;
    view.scores = team ? `Team score: ${state.team_score}` : `You ${state.my_score} · ${partner} ${state.partner_score}`;
    view.best = team && best ? `Best ${best}` : "";
    view.bar = `${view.where} · ${view.scores}${view.best ? ` · ${view.best}` : ""}`;
    if (state.bet_round && state.hearts_left != null) view.bar += ` · ♥ ${state.hearts_left} left`;
    if (state.phase === "round_over") {
      view.end = screens.endView(state, names, best, shelf);
      view.end.results = (state.results || []).map((r) => {
        const said = answersLine(r, partner);
        const scored = team ? (r.team_points ? `+${r.team_points}` : "–")
          : `you +${r.my_points} · ${partner} +${r.partner_points}`;
        return `${r.text} ${said ? `${said}. ` : ""}${scored}`;
      });
      return view;
    }
    const c = state.current;
    if (!c) return view;
    // A Daily-answer question: the guesser sees it as it was asked, quoted.
    const asked = c.daily && c.role === "guesser" ? `${partner} was asked: “${c.text}”` : c.text;
    view.question = { text: asked,
      kind: [c.category, c.daily ? c.date : DIFFICULTY[c.difficulty] || c.difficulty,
        plural(c.points, "point", "points")].join(" · ") };
    if (c.subject) view.spotlight = c.subject === "you" ? "This one's about you" : `This one's about ${partner}`;
    if (state.phase === "judging") { // Shown as the reveal, waiting for Got it or Not quite.
      const j = state.judging || {};
      view.screen = "reveal";
      view.reveal = { title: c.text, cards: [typedCard(c.subject, j.answer_text, j.guess_text, null, partner)],
        total: "", next: null, waiting: j.can_judge ? "" : `Waiting for ${partner} to say if you got it…` };
      if (j.can_judge) view.judge = { ask: `Did ${partner} get it?`, yes: "Got it", no: "Not quite" };
      return view;
    }
    if (state.phase === "reveal") {
      const o = state.outcome || {};
      view.reveal = { title: o.text || c.text, cards: revealCards(o, partner), total: pointsLine(o, partner, team),
        next: "Next" };
      return view;
    }
    view.steps = stepsFor(state, partner);
    view.rank = state.round_type === "rank";
    view.sent = Boolean(state.mine);
    view.picks = state.mine ? { ...state.mine } : null;
    view.waiting = state.mine ? `Sent. Waiting for ${partner}…` : state.partner_done ? `${partner} has answered.`
      : state.carrying_on ? `Sent. Carry on while ${partner} catches up, or come back later.` : "";
    if (c.daily && c.role === "subject") view.waiting = `${partner} is guessing what you answered.`;
    const p = state.previous;
    if (p) {
      const said = answersLine(p, partner);
      view.previous = `Last one: ${p.text} ${said ? `${said}.` : "·"} ${pointsLine(p, partner, team)}`;
    }
    return view;
  }

  // Rank It: each tap adds an item to the end of the order; tapping one
  // already in it takes it out.
  function rankTap(order, id) {
    return order.includes(id) ? order.filter((x) => x !== id) : [...order, id];
  }

  // The submission, once every step has its pick (all `count` items ranked
  // in Rank It); otherwise null and nothing is sent.
  function payloadFor(steps, picks, rank, count = 4) {
    const payload = {};
    for (const step of steps) {
      const pick = picks[step.name];
      if (step.kind === "hearts") { // Optional: nothing picked is no hearts.
        if (typeof pick === "number" && pick > 0) payload[step.name] = pick;
        continue;
      }
      if (step.kind === "text") {
        if (typeof pick !== "string" || !pick.trim()) return null;
        payload[step.name] = pick.trim();
        continue;
      }
      if (rank ? !(Array.isArray(pick) && pick.length === count) : typeof pick !== "number") return null;
      payload[step.name] = rank ? [...pick] : pick;
    }
    return payload;
  }

  return { panel, facing, sideBySide, rankTap, payloadFor, STYLES };
});
