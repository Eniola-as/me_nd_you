// Emoji Decoder (owner, 2026-11-28), in Race or Team up. The server decides
// everything (play.games.guess_together, play.games.emoji_decoder): this only
// turns the state it sends into what the page shows, and works out how long
// the server's timer has left. The answer arrives only at the reveal; in
// Race the other player's guesses and hint never arrive at all. The screens
// every Race / Team up game shares come from play-style-screens.js; this
// adds Emoji Decoder's game screen.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.emojiDecoder = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const screens = typeof module === "object" && module.exports
    ? require("./play-style-screens.js") : self.playStyleScreens;
  const DIFFICULTY = { easy: "Easy", medium: "Medium", hard: "Hard" };
  const STYLES = screens.STYLES;
  const RESULT = { correct: "✓", close: "So close!", wrong: "✗" };

  function plural(n, one, many) {
    return `${n} ${n === 1 ? one : many}`;
  }

  // Whole seconds left on the server's timer. `offset`: the server's clock
  // minus this page's, measured when the state arrived.
  function secondsLeft(deadline, offset, now) {
    if (deadline == null) return null;
    return Math.max(0, Math.ceil((deadline - (now + offset)) / 1000));
  }

  // The server's clock minus this page's (each state carries the server's "now").
  function clockOffset(serverNow, receivedAt) {
    return typeof serverNow === "number" ? serverNow - receivedAt : 0;
  }

  function guessLines(guesses, partner, team) {
    return (guesses || []).map((g) => {
      const who = team ? `${g.by === "you" ? "You" : partner}: ` : "";
      return { text: `${who}${g.text}`, result: g.result, mark: RESULT[g.result] || "" };
    });
  }

  // What the page shows for one state. `names`: {partner}; `best`: the
  // space's best Team up round (or null).
  function panel(state, names = {}, best = null, shelf = null) {
    const partner = names.partner || "Your partner";
    const team = state.style === "team";
    const view = {
      screen: screens.screenFor(state), team, notice: "", start: null, bar: "", where: "", scores: "", best: "",
      kind: "",
      final: "", emoji: "",
      guess: null, guesses: [], hint: "", hintButton: "", giveUp: "", partnerStatus: "", streak: "",
      reveal: null, ready: null, end: null,
    };
    if (state.style_notice) {
      view.notice = `${partner} switched to ${STYLES[state.style_notice.style].label}.`;
    }
    if (state.phase === "choosing") {
      view.start = screens.choiceView(state, names);
      view.shelf = screens.shelfView(shelf, names); // The trophy shelf (scoreboard).
      return view;
    }
    // Where you are (small), and the scores (what matters most) under it.
    view.where = `Round ${state.round} of ${state.rounds} · ${state.number}/${state.total}`;
    // Team up: one shared team score, the main thing; the best small beside it.
    view.scores = team ? `Team score: ${state.team_score}` : `You ${state.my_score} · ${partner} ${state.partner_score}`;
    view.best = team && best ? `Best ${best}` : "";
    view.bar = `${view.where} · ${view.scores}${view.best ? ` · ${view.best}` : ""}`;
    if (state.bet_round && state.hearts_left != null) view.bar += ` · ♥ ${state.hearts_left} left`;
    if (state.phase === "ready") {
      view.ready = screens.readyView(state, partner);
      return view;
    }
    if (state.phase === "round_over") {
      view.end = screens.endView(state, names, best, shelf);
      return view;
    }
    const current = state.current;
    if (!current) return view;
    view.emoji = current.emoji;
    view.kind = [current.category, DIFFICULTY[current.difficulty] || current.difficulty,
      plural(state.points, "point", "points"), plural(current.words, "word", "words")].join(" · ");
    if (state.final) view.final = "Final puzzle: double points!";
    if (state.on_fire) view.streak = `🔥 ${state.streak} in a row`;
    if (state.phase === "reveal") {
      view.reveal = screens.revealView(state, partner);
      // Its own line, as text: the lines above are drawn as emoji.
      const hearts = heartsLine(state.outcome || {}, partner, team);
      if (hearts) view.reveal.hearts = hearts;
      return view;
    }
    if (state.phase === "betting") { // The look: the emoji, and how sure you are. No timer yet.
      view.bet = betView(state, partner, team);
      return view;
    }
    view.guesses = guessLines(state.guesses, partner, team);
    const cost = plural(state.hint_cost, "point", "points");
    if (team) {
      const out = state.tries_left <= 0;
      view.guess = out ? null : { tries: `${plural(state.tries_left, "team try", "team tries")} left` };
      if (state.hint) view.hint = `Hint (${state.hinted_by === "you" ? "you" : partner} asked): ${state.hint}`;
      else view.hintButton = `Hint (costs ${cost})`;
      view.giveUp = state.gave_up ? "" : "Give up";
      view.partnerStatus = state.gave_up && state.partner_gave_up ? ""
        : state.gave_up ? `You want to give up. Waiting for ${partner}.`
        : state.partner_gave_up ? `${partner} wants to give up. Tap Give up too to end it.` : "";
      return view;
    }
    const done = Boolean(state.solved) || state.gave_up || state.tries_left <= 0;
    view.guess = done ? null : { tries: `${plural(state.tries_left, "try", "tries")} left` };
    if (state.solved) view.giveUp = "";
    else if (!done) view.giveUp = "Give up";
    if (state.hint) view.hint = `Hint: ${state.hint}`;
    else if (!done) view.hintButton = `Hint (costs ${cost})`;
    const p = state.partner || {};
    const mine = state.solved ? `You got it! Waiting for ${partner}…`
      : state.gave_up ? "You gave up on this one." : state.tries_left <= 0 ? "You're out of tries." : "";
    const theirs = p.solved ? `${partner} got it!`
      : p.out ? `${partner} is out of this one.`
      : [p.guessed ? `${partner} guessed` : "", p.hinted ? `${p.guessed ? "" : `${partner} `}used a hint` : ""]
        .filter(Boolean).join(" · ");
    view.partnerStatus = [mine, theirs].filter(Boolean).join(" ");
    if (state.partner_on_fire) view.streak = [view.streak, `${partner} 🔥`].filter(Boolean).join(" · ");
    return view;
  }

  // The bet round's look (play.games.bet): "How sure?", 0 to 3 hearts on
  // cracking it. Race: your own pick, once; of the other's, only that they
  // picked. Team up: one bet for you both, the last pick stands.
  function betView(state, partner, team) {
    const left = state.hearts_left || 0;
    const labels = state.hearts_labels || {};
    const options = [{ hearts: 0, text: "No hearts" }];
    for (let n = 1; n <= (state.hearts_most || 3); n += 1) {
      options.push({ hearts: n, text: `${screens.hearts(n)} ${labels[n] || ""}`.trim(), disabled: n > left });
    }
    const shown = (n) => (n ? screens.hearts(n) : "no hearts");
    const bet = {
      ask: `${team ? "How sure are you two that you'll crack it?" : "How sure are you that you'll crack it?"} ♥ ${left} left`,
      options, picked: null, locked: false, status: "",
    };
    if (team) {
      if (state.hearts_by) bet.picked = state.my_hearts;
      bet.status = state.hearts_by === "partner" ? `${partner} picked ${shown(state.my_hearts)} for you both. Change it if you like.`
        : state.hearts_by === "you" ? `You picked ${shown(state.my_hearts)} for you both.${state.partner_bet ? "" : ` Waiting for ${partner}…`}`
        : "";
      return bet;
    }
    if (state.my_bet) {
      bet.picked = state.my_hearts;
      bet.locked = true;
      bet.status = state.partner_bet ? `${partner} has picked too. Here comes the timer…`
        : `You bet ${shown(state.my_hearts)}. Waiting for ${partner}…`;
    } else if (state.partner_bet) {
      bet.status = `${partner} has picked.`;
    }
    return bet;
  }

  // The reveal's hearts: what each bet, won (+) or lost (−).
  function heartsLine(o, partner, team) {
    const one = (n, right) => (n ? `${screens.hearts(n)} ${right ? "+" : "−"}${n}` : "none");
    if (team) return "team_hearts" in o ? `Hearts: ${one(o.team_hearts, Boolean(o.solved_by))}` : "";
    if (!("my_hearts" in o)) return "";
    const solved = new Set((o.solved || []).map((s) => s.who));
    return `Hearts: you ${one(o.my_hearts, solved.has("you"))} · ${partner} ${one(o.partner_hearts, solved.has("partner"))}`;
  }

  // A guess that came back "stale" (the other player acted at the same
  // moment) is sent again if the same puzzle is still being guessed; the
  // server then decides who was first.
  function resendStale(pending, state) {
    return Boolean(pending && pending.stale && state && state.phase === "guessing" && state.current
      && state.current.key === pending.card);
  }

  // The deadline the page nudges the server about once its timer reaches 0:
  // the puzzle's while guessing, the reveal's after that. Null otherwise.
  function nudgeAt(state) {
    if (!state) return null;
    if (state.phase === "guessing") return state.deadline;
    if (state.phase === "betting") return state.look_until; // The look's end: the timer starts.
    if (state.phase === "reveal") return state.reveal_until;
    return null;
  }

  return { panel, secondsLeft, clockOffset, resendStale, nudgeAt, STYLES };
});
