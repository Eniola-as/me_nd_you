// The sound states every Race / Team up game shares (owner, 2026-11-28),
// worked out from the room's state alone (play.games.guess_together):
// which music layers play, how fast the countdown ticks, and which
// stingers a change from one room version to the next calls for. A game's
// sound set (e.g. emoji-decoder-set.js) supplies how each one sounds.
//
// Tension only in its moments, never all the time: a close race (Race,
// within 2 points after 2 puzzles), the final puzzle while it's guessed,
// and the last 10 seconds of a timer. A big lead goes softer ("relaxed"),
// not more intense. Team up's "on pace" layer starts from the 3rd puzzle
// and, once it changes, holds for at least one full puzzle.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.playStyleSound = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const CLOSE_GAP = 2;
  const CLOSE_AFTER = 2; // Puzzles played.
  const RELAXED_GAP = 6;
  const ON_PACE_FROM = 3; // The puzzle number.
  const COUNTDOWN_FROM = 10; // Seconds.
  const STREAK_FIRE = 3;
  const PITCH_CAP = 5;

  // Ticks per beat in the last seconds: faster towards 0.
  function countdownRate(seconds) {
    if (seconds == null || seconds <= 0 || seconds > COUNTDOWN_FROM) return 0;
    return seconds > 6 ? 1 : seconds > 3 ? 2 : 4;
  }

  // Each correct answer past 3 in a row is one step higher, up to the cap.
  function pitchStep(streak) {
    return Math.min(PITCH_CAP, Math.max(0, streak - STREAK_FIRE));
  }

  function played(state) {
    return state.phase === "reveal" || state.phase === "round_over" ? state.number : state.number - 1;
  }

  // Team up: the round's score so far, against the best round's share.
  function onPaceNow(state, best) {
    if (!best || state.number < ON_PACE_FROM || !state.round_possible) return false;
    return state.team_score >= best * (state.possible_so_far / state.round_possible);
  }

  // The layers to play, and the countdown. `memory` (kept by the page)
  // holds on-pace between calls so it doesn't flip back and forth.
  function chooseLayers(state, { best = null, secondsLeft = null } = {}, memory = {}) {
    const layers = ["base"];
    if (!state) return { layers, countdown: 0, memory };
    const guessing = state.phase === "guessing";
    if (state.style === "team") {
      if (memory.round !== state.round) Object.assign(memory, { round: state.round, onPace: false, since: null });
      const now = onPaceNow(state, best);
      if (now !== memory.onPace && (memory.since === null || state.number >= memory.since + 1)) {
        memory.onPace = now;
        memory.since = state.number;
      }
      if (memory.onPace) layers.push("onPace");
    } else if (state.style === "race" && state.phase !== "choosing") {
      const gap = Math.abs((state.my_score || 0) - (state.partner_score || 0));
      if (gap >= RELAXED_GAP) layers.push("relaxed");
      else if (gap <= CLOSE_GAP && played(state) >= CLOSE_AFTER) layers.push("close");
    }
    if (guessing && state.final) layers.push("final");
    return { layers, countdown: guessing ? countdownRate(secondsLeft) : 0, memory };
  }

  function mine(state) {
    return (state.guesses || []).filter((g) => g.by === undefined || g.by === "you");
  }

  function theirs(state) {
    return (state.guesses || []).filter((g) => g.by === "partner");
  }

  // The stingers a change from `before` to `after` calls for.
  function cuesFor(before, after) {
    const cues = [];
    if (!before || !after) return cues;
    const team = after.style === "team";
    const samePuzzle = before.current && after.current && before.current.key === after.current.key;
    if (samePuzzle) {
      for (const g of mine(after).slice(mine(before).length)) {
        if (g.result === "correct") {
          // The streak is counted when the puzzle ends: already, if this ended it.
          const streak = after.phase !== "guessing" ? after.streak || 0 : (after.streak || 0) + 1;
          cues.push({ cue: "correct", step: pitchStep(streak) });
        } else {
          cues.push({ cue: g.result });
        }
      }
      for (const g of theirs(after).slice(theirs(before).length)) {
        cues.push({ cue: g.result === "correct" ? "partner_got_it" : g.result });
      }
      if (!before.hint && after.hint) cues.push({ cue: "hint" });
      const was = before.partner || {};
      const is = after.partner || {};
      if (!was.hinted && is.hinted) cues.push({ cue: "hint" });
      if (!was.solved && is.solved) cues.push({ cue: "partner_got_it" });
      if (before.phase === "guessing" && after.phase === "reveal" && after.outcome && after.outcome.timed_out) {
        cues.push({ cue: "times_up" });
      }
    }
    const started = after.phase === "guessing" && after.current
      && (!before.current || before.current.key !== after.current.key || before.phase !== "guessing");
    if (started && after.final) cues.push({ cue: "final" });
    if (before.phase !== "round_over" && after.phase === "round_over") {
      if (after.game_over) {
        if (team || after.game_winner === "you" || after.game_winner === "tie") cues.push({ cue: "game_won" });
      } else if (team ? after.new_best : after.round_winner === "you") {
        cues.push({ cue: "round_won" });
      }
      // A badge earned: the round-won sound, unless one is already playing; no
      // confetti (that stays for new bests and wins; owner, 2026-12-03).
      const celebrating = cues.some((c) => c.cue === "round_won" || c.cue === "game_won");
      if (!celebrating && after.news && (after.news.badges || []).length) cues.push({ cue: "badge" });
    }
    return cues;
  }

  // Cues from the room's versions: the first state after a load, a reload
  // or a reconnect only sets where things stand (nothing is played late),
  // and a version seen before is never played twice.
  function createCueTracker() {
    let last = null;
    let version = 0;
    return {
      next(message) {
        if (!message || !message.state) return [];
        if (last === null) {
          last = message.state;
          version = message.version;
          return [];
        }
        if (message.version <= version) return [];
        const cues = cuesFor(last, message.state);
        last = message.state;
        version = message.version;
        return cues;
      },
      rebase() {
        last = null;
      },
    };
  }

  // The confetti a cue calls for: a small burst for a round won (Race) or a
  // new best (Team up), a bigger one for the game. Same moments as the sound.
  function celebrationFor(cue) {
    return cue === "round_won" ? "small" : cue === "game_won" ? "big" : null;
  }

  return { chooseLayers, countdownRate, pitchStep, cuesFor, createCueTracker, onPaceNow, celebrationFor };
});
