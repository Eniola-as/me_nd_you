// Game sounds (owner, 2026-11-28): one small engine, made with the Web Audio
// API (no audio files, no packages). Each game registers its own sound set:
// a tempo, music layers that loop together on that tempo, a countdown tick
// and short stingers. Emoji Decoder is the first; no other mode has sound.
//
// - On by default; off is kept on this device only (Settings and the game's
//   mute button share it), and takes effect at once.
// - Nothing sounds until the first tap: browsers require it. On iPhone the
//   audio session is "ambient", so the silent switch silences it.
// - Layers fade in and out over one beat, starting on the beat; never cut.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.meYouSound = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const KEY = "meyou-game-sounds";
  // The master level: the loudest moment the game can make (a close race on
  // the final puzzle, the fast countdown and a correct answer at once)
  // peaks at about 0.3 of full scale (owner, 2026-11-28); far from clipping.
  const VOLUME = 0.34;
  const LOOKAHEAD = 0.12; // Seconds of notes scheduled ahead.
  const STEPS_PER_BEAT = 4; // Sixteenths.

  function isOn(storage) {
    try {
      return !storage || storage.getItem(KEY) !== "off";
    } catch (e) {
      return true; // Storage blocked: the default.
    }
  }

  function setOn(storage, on) {
    try {
      if (storage) storage.setItem(KEY, on ? "on" : "off");
    } catch (e) {
      // Not remembered on this device; nothing else to do.
    }
  }

  // The first beat at or after `time`, counting from `start` at `bpm`.
  function nextBeat(time, start, bpm) {
    const beat = 60 / bpm;
    const beats = Math.ceil((time - start) / beat - 1e-9);
    return start + Math.max(0, beats) * beat;
  }

  function createSoundEngine({
    AudioContextImpl = typeof window !== "undefined" ? window.AudioContext || window.webkitAudioContext : null,
    storage = null,
    nav = typeof navigator !== "undefined" ? navigator : {},
    every = (fn, ms) => setInterval(fn, ms),
    stopEvery = (id) => clearInterval(id),
  } = {}) {
    const sets = {};
    let set = null;
    let ctx = null;
    let master = null;
    let start = 0;
    let step = 0; // The next sixteenth to schedule.
    let timer = null;
    const gains = {}; // Layer name -> its gain node.
    let wanted = ""; // The layers asked for last, as a key.
    let countdown = 0; // Ticks per beat (0: none).

    function register(name, soundSet) {
      sets[name] = soundSet;
      if (!set) set = soundSet;
    }

    function use(name) {
      set = sets[name] || set;
    }

    // Called from the first tap (and any later one: harmless).
    function unlock() {
      if (!AudioContextImpl || !set) return false;
      try {
        // iPhone (Safari 17+): play like a game, under the silent switch.
        if (nav && nav.audioSession) nav.audioSession.type = "ambient";
      } catch (e) {
        // Older browsers: their default already follows the switch.
      }
      if (!ctx) {
        ctx = new AudioContextImpl();
        master = ctx.createGain();
        master.gain.setValueAtTime(isOn(storage) ? VOLUME : 0, ctx.currentTime);
        master.connect(ctx.destination);
        for (const name of Object.keys(set.layers)) {
          gains[name] = ctx.createGain();
          gains[name].gain.setValueAtTime(0, ctx.currentTime);
          gains[name].connect(master);
          gains[name].target = 0; // Silent, and its notes not scheduled, until it's wanted.
          gains[name].audible = false;
        }
        start = ctx.currentTime + 0.05;
        step = 0;
        timer = every(schedule, 25);
      }
      if (ctx.state !== "running" && ctx.resume) ctx.resume();
      return true;
    }

    // Notes for every layer that might be heard, a little ahead of time.
    function schedule() {
      if (!ctx) return;
      const sixteenth = 60 / set.bpm / STEPS_PER_BEAT;
      while (start + step * sixteenth < ctx.currentTime + LOOKAHEAD) {
        const time = start + step * sixteenth;
        for (const [name, layer] of Object.entries(set.layers)) {
          if (gains[name].audible) layer.step(ctx, gains[name], time, step, sixteenth * STEPS_PER_BEAT);
        }
        if (countdown && step % (STEPS_PER_BEAT / countdown) === 0) set.countdown(ctx, master, time, countdown);
        step++;
      }
    }

    // Which layers play now. Each one that changes fades over one beat,
    // from the next beat; a layer another one ducks plays quieter.
    function setLayers(layers, ticks = 0) {
      countdown = ticks;
      const key = layers.slice().sort().join(",");
      if (!ctx || key === wanted) return;
      wanted = key;
      const beat = 60 / set.bpm;
      const at = nextBeat(ctx.currentTime, start, set.bpm);
      for (const [name, layer] of Object.entries(set.layers)) {
        let target = layers.includes(name) ? layer.gain : 0;
        for (const other of layers) {
          const ducks = set.layers[other] && set.layers[other].ducks;
          if (ducks && ducks[name] !== undefined) target *= ducks[name];
        }
        const gain = gains[name];
        if (gain.target === target) continue;
        const from = gain.target || 0;
        gain.target = target;
        gain.audible = true;
        gain.gain.cancelScheduledValues(at);
        gain.gain.setValueAtTime(from, at);
        gain.gain.linearRampToValueAtTime(target, at + beat);
        if (target === 0) {
          // Stop scheduling its notes once it has faded out.
          const done = at + beat;
          setTimeout(() => {
            if (gain.target === 0 && ctx.currentTime >= done) gain.audible = false;
          }, Math.max(0, (done - ctx.currentTime) * 1000 + 50));
        }
      }
    }

    // A stinger, over the music, now.
    function play(cue, options = {}) {
      if (!ctx || !set || !set.stingers[cue] || !isOn(storage)) return;
      set.stingers[cue](ctx, master, ctx.currentTime + 0.01, options);
    }

    function setOnHere(on) {
      setOn(storage, on);
      if (master) master.gain.setValueAtTime(on ? VOLUME : 0, ctx.currentTime);
    }

    function close() {
      if (timer !== null) stopEvery(timer);
      timer = null;
    }

    return {
      VOLUME, register, use, unlock, setLayers, play, close,
      setOn: setOnHere,
      isOn: () => isOn(storage),
      // For tests and the page.
      master: () => master,
      layerGain: (name) => gains[name],
      startedAt: () => start,
    };
  }

  return { KEY, VOLUME, isOn, setOn, nextBeat, createSoundEngine };
});
