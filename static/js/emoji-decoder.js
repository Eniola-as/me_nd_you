// Emoji Decoder (owner, 2026-11-28), in Race or Team up. The server decides
// everything (play.games.guess_together, play.games.emoji_decoder): this only
// turns the state it sends into what the page shows, and works out how long
// the server's timer has left. The answer arrives only at the reveal; in
// Race the other player's guesses and hint never arrive at all.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.emojiDecoder = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const DIFFICULTY = { easy: "Easy", medium: "Medium", hard: "Hard" };
  const STYLES = {
    race: { label: "Race", about: "Race each other. First to solve it scores most." },
    team: { label: "Team up", about: "Solve them together and beat your best round." },
  };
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
  function panel(state, names = {}, best = null) {
    const partner = names.partner || "Your partner";
    const team = state.style === "team";
    const view = {
      screen: state.phase, team, notice: "", start: null, bar: "", kind: "", final: "", emoji: "",
      guess: null, guesses: [], hint: "", hintButton: "", giveUp: "", partnerStatus: "", streak: "",
      reveal: null, ready: null, end: null,
    };
    if (state.style_notice) {
      view.notice = `${partner} switched to ${STYLES[state.style_notice.style].label}.`;
    }
    if (state.phase === "choosing") {
      view.start = {
        styles: (state.styles || ["race", "team"]).map((value) => ({
          value, label: STYLES[value].label, about: STYLES[value].about, selected: value === state.style,
        })),
      };
      return view;
    }
    const where = `Round ${state.round} of ${state.rounds} · ${state.number}/${state.total}`;
    view.bar = team
      ? `${where} · Team ${state.team_score}${best ? ` · Best ${best}` : ""}`
      : `${where} · You ${state.my_score} · ${partner} ${state.partner_score}`;
    if (state.phase === "ready") {
      const ready = state.ready || {};
      view.ready = {
        previous: state.previous ? `Last one: ${state.previous.emoji} ${state.previous.answer}` : "",
        mine: Boolean(ready.mine),
        status: ready.mine ? `Waiting for ${partner}…` : ready.partner ? `${partner} is ready.` : "",
        confirm: `Start without ${partner}? The timer starts now.`,
      };
      return view;
    }
    if (state.phase === "round_over") {
      view.end = roundEnd(state, partner, team, best);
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
      view.reveal = reveal(state, partner, team);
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

  function reveal(state, partner, team) {
    const o = state.outcome || {};
    const lines = [];
    if (team) {
      if (o.solved_by) lines.push(`${o.solved_by === "you" ? "You" : partner} got it: team +${o.team_points}`);
      else lines.push("Not this time.");
    } else if (o.solved && o.solved.length) {
      for (const s of o.solved) {
        const points = s.who === "you" ? o.my_points : o.partner_points;
        lines.push(`${s.who === "you" ? "You" : partner} got it${s.place === 1 ? " first" : " too"}: +${points}`);
      }
    } else {
      lines.push("Nobody got it.");
    }
    const ready = state.ready || {};
    return {
      title: o.timed_out ? "Time's up!" : "The answer",
      answer: o.answer || "",
      lines,
      next: ready.mine ? `Waiting for ${partner}…` : "Next",
    };
  }

  function roundEnd(state, partner, team, best) {
    const last = state.round >= state.rounds;
    const end = {
      title: `Round ${state.round} of ${state.rounds} done`,
      results: (state.results || []).map((r) => {
        if (team) return `${r.emoji} ${r.answer}: ${r.team_points ? `+${r.team_points}` : "–"}`;
        return `${r.emoji} ${r.answer}: you +${r.my_points} · ${partner} +${r.partner_points}`;
      }),
      winner: "", score: "", celebrate: "", game: "",
      button: last ? { action: "new_game", label: "New game" } : { action: "next_round", label: "Next round" },
    };
    if (team) {
      end.score = `Round score: ${state.team_score}`;
      end.winner = state.new_best ? "New best!" : best ? `Your best round: ${best}` : "";
      end.celebrate = state.new_best ? "new_best" : "";
      if (last) {
        end.game = `Game total: ${state.team_total}. Well played, together!`;
        end.celebrate = state.new_best ? "new_best game_done" : "game_done";
      }
    } else {
      end.score = `You ${state.my_score} · ${partner} ${state.partner_score}`;
      end.winner = state.round_winner === "you" ? `You win round ${state.round}!`
        : state.round_winner === "partner" ? `${partner} wins round ${state.round}!` : "It's a tie!";
      end.celebrate = state.round_winner === "you" ? "round_won" : "";
      if (last) {
        const totals = state.totals || {};
        end.game = state.game_winner === "you" ? "You win the game!"
          : state.game_winner === "partner" ? `${partner} wins the game!` : "It's a tie!";
        end.game += ` You ${totals.mine} · ${partner} ${totals.partner}`;
        end.celebrate = state.game_winner === "partner" ? "" : "game_won";
      }
    }
    return end;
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
    if (state.phase === "reveal") return state.reveal_until;
    return null;
  }

  return { panel, secondsLeft, clockOffset, resendStale, nudgeAt, STYLES };
});
