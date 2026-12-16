// The screens every Race / Team up game shares (owner, 2026-11-28): one main
// job per screen, each with one main button. "How do you want to play?",
// the game itself (the game's own), the reveal, "Ready?", the round's end
// and the game's end. Worked out from the room's state alone
// (play.games.guess_together); a game supplies only its game screen and its
// rules. "How to play" shows the first time on each device.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.playStyleScreens = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const STYLES = {
    race: { label: "Race", about: "Play against each other. First to solve it scores most." },
    team: { label: "Team up", about: "Play together. Share the tries and beat your best round." },
  };
  const HOW_TO_KEY = "meyou-how-to-play-";

  function screenFor(state) {
    if (!state || state.phase === "choosing") return "choose";
    if (state.phase === "round_over") return state.game_over ? "game_end" : "round_end";
    return { guessing: "game", reveal: "reveal", ready: "ready" }[state.phase] || "game";
  }

  // "How do you want to play?": two big cards, the pick marked, and who
  // picked it, live for both. `about` lets a game word its own cards.
  function choiceView(state, names = {}, about = {}) {
    const partner = names.partner || "Your partner";
    const label = STYLES[state.style].label;
    return {
      styles: (state.styles || ["race", "team"]).map((value) => ({
        value, label: STYLES[value].label, about: about[value] || STYLES[value].about,
        selected: value === state.style,
      })),
      live: state.style_by === "partner" ? `${partner} picked ${label}`
        : state.style_by === "you" ? `You picked ${label}` : `${label} is picked. Either of you can change it.`,
    };
  }

  function revealView(state, partner) {
    const o = state.outcome || {};
    const lines = [];
    if (state.style === "team") {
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

  function readyView(state, partner) {
    const ready = state.ready || {};
    return {
      previous: state.previous ? `Last one: ${state.previous.emoji} ${state.previous.answer}` : "",
      mine: Boolean(ready.mine),
      status: ready.mine ? `Waiting for ${partner}…` : ready.partner ? `${partner} is ready.` : "",
      confirm: `Start without ${partner}? The timer starts now.`,
    };
  }

  // The bet round's hearts as drawn (play.games.bet): ♥ per heart.
  function hearts(n) {
    return "♥".repeat(n || 0);
  }

  // A signed change: +4, −2 (a real minus), +0.
  function signed(n) {
    return n < 0 ? `−${-n}` : `+${n || 0}`;
  }

  // The best a round is measured against: the bet round's own in round 3
  // (owner, 2026-12-13: bet rounds only compared with bet rounds).
  function bestFor(state, message) {
    if (!message) return null;
    return (state && state.bet_round ? message.best_bet_round : message.best_round) || null;
  }

  // Stars as drawn: the count comes from the server (play_style.stars).
  function starLine(count) {
    return count ? "★".repeat(count) + "☆".repeat(3 - count) : "";
  }

  // The Race record between you (the space's, from this player's side).
  function recordLine(race, partner) {
    if (!race) return "";
    const ties = race.ties ? ` · ${race.ties} ${race.ties === 1 ? "tie" : "ties"}` : "";
    return `You ${race.you} – ${race.partner} ${partner}${ties}`;
  }

  // What a round brought: badges and a title, by name.
  function newsLine(news) {
    if (!news) return "";
    const parts = [];
    if (news.badges && news.badges.length) {
      parts.push(`New badge${news.badges.length === 1 ? "" : "s"}: ${news.badges.map((b) => `🏅 ${b}`).join(", ")}`);
    }
    if (news.title) parts.push(`New title: ${news.title}`);
    return parts.join(" · ");
  }

  // The round's end (one way on: the next round) or the game's (play again,
  // or another way to play, or another game). Scoreboard (owner, 2026-12-03):
  // stars, "Your best", the Race record and what's new; nothing below the button.
  function endView(state, names = {}, best = null, shelf = null) {
    const partner = names.partner || "Your partner";
    const team = state.style === "team";
    const last = Boolean(state.game_over);
    const stars = state.stars || {};
    const end = {
      title: last ? "Game over" : `Round ${state.round} of ${state.rounds} done`,
      results: (state.results || []).map((r) => {
        if (team) return `${r.emoji} ${r.answer}: ${r.team_points ? `+${r.team_points}` : "–"}`;
        return `${r.emoji} ${r.answer}: you +${r.my_points} · ${partner} +${r.partner_points}`;
      }),
      rounds: (state.rounds_played || []).map((r, i) => (team ? `Round ${i + 1} · Team score: ${r.team}`
        : `Round ${i + 1} · You ${r.mine} · ${partner} ${r.partner}`)),
      winner: "", score: "", celebrate: "", game: "",
      stars: starLine(last ? stars.game : stars.round), best: "", bestAccent: false, news: newsLine(state.news),
      button: last ? { action: "new_game", label: "Play again" } : { action: "next_round", label: "Next round" },
      more: last ? [{ action: "change", label: "Change how you play" }, { action: "games", label: "Back to games" }]
        : [],
    };
    if (team) {
      // The round score big, "Your best" small under it; a new best stays big
      // (owner, 2026-12-03). The bet round's best is its own.
      const betting = Boolean(state.bet_round);
      end.winner = state.new_best ? "New best!" : `Round score: ${state.team_score}`;
      end.score = state.new_best ? `Round score: ${state.team_score}`
        : best ? `Your ${betting ? "best bet round" : "best"}: ${best}` : "";
      end.celebrate = state.new_best ? "new_best" : "";
      if (last) {
        end.game = "Well played, together!";
        end.score = `Game total: ${state.team_total}`;
        end.celebrate = state.new_best ? "new_best game_done" : "game_done";
        const thisGame = Math.max(0, ...(state.rounds_played || []).map((r) => r.team));
        if (betting) {
          end.best = state.new_best ? `New best bet round: ${best}!`
            : best ? `Bet round: ${state.team_score} · Your best bet round: ${best}` : "";
        } else {
          end.best = state.new_best ? `New best round: ${best}!`
            : best ? `Best round this game: ${thisGame} · Your best: ${best}` : "";
        }
        end.bestAccent = Boolean(state.new_best);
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
        end.score = `You ${totals.mine} · ${partner} ${totals.partner}`;
        end.celebrate = state.game_winner === "partner" ? "" : "game_won";
        const record = recordLine(shelf && shelf.race, partner);
        end.best = record ? `Race record: ${record}` : "";
      }
    }
    return end;
  }

  // The trophy shelf on the start screen: compact, this space only. Nothing
  // in it ever goes down; one quiet line until there's something on it.
  // `noun`: what the game calls what's solved (Emoji Decoder: puzzles).
  function shelfView(shelf, names = {}, noun = ["puzzle", "puzzles"]) {
    const partner = names.partner || "Your partner";
    const s = shelf || {};
    if (!s.solved && !s.best && !s.best_bet && !(s.badges || []).length && !s.race) {
      return { empty: true, lines: ["Your shelf fills up as you play."] };
    }
    const solved = `${s.solved} ${s.solved === 1 ? noun[0] : noun[1]} solved`;
    const lines = [s.title ? `🏆 ${s.title} · ${solved}` : solved];
    // The next title, until the top one is reached (owner, 2026-12-03).
    if (s.next && s.next_title) lines.push(`Next title: ${s.next_title} at ${s.next} (${s.next - s.solved} to go)`);
    // 🏅 for badges; ★ only for stars.
    const proud = [...(s.best ? [`Team best: ${s.best}`] : []), ...(s.best_bet ? [`Best bet round: ${s.best_bet}`] : []),
      ...(s.badges || []).map((b) => `🏅 ${b}`)];
    if (proud.length) lines.push(proud.join(" · "));
    if (s.race) lines.push(`Race: ${recordLine(s.race, partner)}`);
    return { empty: false, lines };
  }

  function seenHowTo(storage, game) {
    try {
      return Boolean(storage) && storage.getItem(HOW_TO_KEY + game) === "seen";
    } catch (e) {
      return false; // Can't tell: show it.
    }
  }

  function markHowTo(storage, game) {
    try {
      if (storage) storage.setItem(HOW_TO_KEY + game, "seen");
    } catch (e) {
      // Not remembered on this device: it may show again.
    }
  }

  return { STYLES, screenFor, choiceView, revealView, readyView, endView, shelfView, seenHowTo, markHowTo, hearts,
    signed, bestFor };
});
