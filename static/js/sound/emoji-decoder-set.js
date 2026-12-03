// Emoji Decoder's sound set (owner, 2026-11-28), for the engine in
// engine.js: everything in C major pentatonic (C D E G A) at one calm tempo,
// so the layers and the stingers always fit together. Quiet, light sounds;
// the music is a loop of two bars (C, then A minor).
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.meYouSoundSets = Object.assign(root.meYouSoundSets || {}, { emojiDecoder: factory() });
  }
})(typeof self !== "undefined" ? self : this, function () {
  const BPM = 92;
  const KEY_CLASSES = [0, 2, 4, 7, 9]; // C D E G A.
  const NAMES = { 0: "C", 2: "D", 4: "E", 7: "G", 9: "A" };

  // Only notes of the key exist here: a note outside it can't be played.
  const N = {};
  const SCALE = []; // Every note of the key, low to high (for the streak's steps).
  for (let midi = 24; midi <= 96; midi++) {
    const pitchClass = midi % 12;
    if (!KEY_CLASSES.includes(pitchClass)) continue;
    const hz = 440 * 2 ** ((midi - 69) / 12);
    N[`${NAMES[pitchClass]}${Math.floor(midi / 12) - 1}`] = hz;
    SCALE.push(hz);
  }

  function inKey(hz) {
    const midi = Math.round(69 + 12 * Math.log2(hz / 440));
    return KEY_CLASSES.includes(((midi % 12) + 12) % 12);
  }

  function note(name) {
    if (!(name in N)) throw new Error(`${name} isn't in the key`);
    return N[name];
  }

  // One soft note: a quick rise and a gentle fade, never a click.
  function tone(ctx, out, time, name, { type = "triangle", dur = 0.3, gain = 0.2, attack = 0.01 } = {}) {
    const hz = typeof name === "number" ? name : note(name);
    const osc = ctx.createOscillator();
    const env = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(hz, time);
    env.gain.setValueAtTime(0, time);
    env.gain.linearRampToValueAtTime(gain, time + attack);
    env.gain.linearRampToValueAtTime(0, time + dur);
    osc.connect(env);
    env.connect(out);
    osc.start(time);
    osc.stop(time + dur + 0.05);
  }

  let noiseBuffer = null;
  function hat(ctx, out, time, gain) {
    if (!noiseBuffer) {
      noiseBuffer = ctx.createBuffer(1, Math.floor(ctx.sampleRate * 0.05), ctx.sampleRate);
      const data = noiseBuffer.getChannelData(0);
      for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
    }
    const src = ctx.createBufferSource();
    const filter = ctx.createBiquadFilter();
    const env = ctx.createGain();
    src.buffer = noiseBuffer;
    filter.type = "highpass";
    filter.frequency.setValueAtTime(7000, time);
    env.gain.setValueAtTime(gain, time);
    env.gain.linearRampToValueAtTime(0, time + 0.04);
    src.connect(filter);
    filter.connect(env);
    env.connect(out);
    src.start(time);
    src.stop(time + 0.05);
  }

  // A soft kick: a low note of the key that drops away quickly.
  function kick(ctx, out, time, gain) {
    const osc = ctx.createOscillator();
    const env = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(note("C3"), time);
    osc.frequency.linearRampToValueAtTime(note("C2"), time + 0.08);
    env.gain.setValueAtTime(0, time);
    env.gain.linearRampToValueAtTime(gain, time + 0.005);
    env.gain.linearRampToValueAtTime(0, time + 0.18);
    osc.connect(env);
    env.connect(out);
    osc.start(time);
    osc.stop(time + 0.2);
  }

  // A soft snare: a short burst of mid-range noise.
  function snare(ctx, out, time, gain) {
    if (!noiseBuffer) hat(ctx, ctx.createGain(), time, 0); // Makes the shared noise.
    const src = ctx.createBufferSource();
    const filter = ctx.createBiquadFilter();
    const env = ctx.createGain();
    src.buffer = noiseBuffer;
    filter.type = "bandpass";
    filter.frequency.setValueAtTime(1800, time);
    env.gain.setValueAtTime(gain, time);
    env.gain.linearRampToValueAtTime(0, time + 0.05);
    src.connect(filter);
    filter.connect(env);
    env.connect(out);
    src.start(time);
    src.stop(time + 0.06);
  }

  // A rising line for the final puzzle: up the key, one note a beat.
  const RISE = ["A3", "C4", "D4", "E4", "G4", "A4", "C5", "D5"];

  // Two bars: C major, then A minor.
  const CHORDS = [["C4", "E4", "G4", "C5"], ["A3", "C4", "E4", "A4"]];
  const BASS = ["C3", "A2"];
  const PAD = [["C4", "E4", "G4"], ["A3", "C4", "E4"]];
  const BELLS = ["G5", "A5", "C6", "E6"];

  const layers = {
    // Light and calm, under everything.
    base: {
      gain: 0.9,
      step(ctx, out, time, step, beat) {
        const bar = Math.floor(step / 16) % 2;
        if (step % 2 === 0) tone(ctx, out, time, CHORDS[bar][(step / 2) % 4], { gain: 0.16, dur: beat * 0.45 });
        if (step % 8 === 0) tone(ctx, out, time, BASS[bar], { type: "sine", gain: 0.28, dur: beat * 1.8 });
      },
    },
    // Close race: a lively rhythm on the same tempo. A soft kick on every
    // beat, a snare on 2 and 4, eighth-note hats (the off-beats stronger)
    // and a bouncing bass on the eighths.
    close: {
      gain: 0.9,
      step(ctx, out, time, step, beat) {
        const bar = Math.floor(step / 16) % 2;
        if (step % 4 === 0) kick(ctx, out, time, 0.2);
        if (step % 8 === 4) snare(ctx, out, time, 0.16);
        if (step % 2 === 0) hat(ctx, out, time, step % 4 === 2 ? 0.14 : 0.07);
        if (step % 2 === 0) {
          const octave = step % 4 === 0 ? BASS[bar] : BASS[bar].replace(/\d$/, (n) => String(Number(n) + 1));
          tone(ctx, out, time, octave, { type: "triangle", gain: 0.14, dur: beat * 0.4 });
        }
      },
    },
    // Someone well ahead: softer, a warm pad, and the base drops.
    relaxed: {
      gain: 0.5,
      ducks: { base: 0.5 },
      step(ctx, out, time, step, beat) {
        if (step % 16 !== 0) return;
        for (const name of PAD[Math.floor(step / 16) % 2]) {
          tone(ctx, out, time, name, { type: "sine", gain: 0.07, attack: beat, dur: beat * 4 });
        }
      },
    },
    // Team up on pace: a warm, hopeful bell line.
    onPace: {
      gain: 0.6,
      step(ctx, out, time, step, beat) {
        if (step % 6 === 0) tone(ctx, out, time, BELLS[(step / 6) % 4], { type: "sine", gain: 0.1, dur: beat * 0.9 });
      },
    },
    // The double-points puzzle: rising tension. A pulsing low A on the
    // eighths, and a line climbing the key one note a beat, louder as it
    // climbs, through a filter that opens across the two bars.
    final: {
      gain: 0.9,
      step(ctx, out, time, step, beat) {
        const position = step % 32; // Where in the two bars.
        if (step % 2 === 0) {
          tone(ctx, out, time, "A2", { type: "sawtooth", gain: 0.06 + 0.04 * (position / 32), dur: beat * 0.35 });
        }
        if (step % 4 !== 0) return;
        const index = position / 4;
        const osc = ctx.createOscillator();
        const filter = ctx.createBiquadFilter();
        const env = ctx.createGain();
        const peak = 0.06 + 0.1 * (index / (RISE.length - 1));
        osc.type = "sawtooth";
        osc.frequency.setValueAtTime(note(RISE[index]), time);
        filter.type = "lowpass";
        filter.frequency.setValueAtTime(600 + 2600 * (position / 32), time);
        env.gain.setValueAtTime(0, time);
        env.gain.linearRampToValueAtTime(peak, time + beat * 0.25);
        env.gain.linearRampToValueAtTime(0, time + beat * 0.95);
        osc.connect(filter);
        filter.connect(env);
        env.connect(out);
        osc.start(time);
        osc.stop(time + beat);
      },
    },
  };

  // The last 10 seconds: a short, high tick; higher in the last 3.
  function countdown(ctx, out, time, rate) {
    tone(ctx, out, time, rate >= 4 ? "G6" : "E6", { type: "square", gain: 0.05, attack: 0.002, dur: 0.03 });
  }

  function run(ctx, out, time, names, spacing, options) {
    names.forEach((name, i) => tone(ctx, out, time + i * spacing, name, options));
  }

  const stingers = {
    // Bright and rising; each step of a streak starts one note higher.
    correct(ctx, out, time, { step = 0 } = {}) {
      const first = SCALE.indexOf(N.C5) + step;
      [0, 2, 4].forEach((offset, i) => tone(ctx, out, time + i * 0.07, SCALE[first + offset],
        { gain: 0.22, dur: 0.28 }));
    },
    // Soft and low, falling: never harsh.
    wrong(ctx, out, time) {
      run(ctx, out, time, ["A3", "G3"], 0.15, { type: "sine", gain: 0.14, dur: 0.25 });
    },
    // Soft and rising: hopeful, and nothing like wrong.
    close(ctx, out, time) {
      run(ctx, out, time, ["E4", "G4", "A4"], 0.09, { type: "sine", gain: 0.13, attack: 0.03, dur: 0.3 });
    },
    partner_got_it(ctx, out, time) {
      run(ctx, out, time, ["G4", "C5"], 0.12, { type: "sine", gain: 0.17, dur: 0.4 });
    },
    hint(ctx, out, time) {
      tone(ctx, out, time, "E5", { type: "sine", gain: 0.12, dur: 0.6 });
      tone(ctx, out, time + 0.02, "E6", { type: "sine", gain: 0.04, dur: 0.5 });
    },
    times_up(ctx, out, time) {
      run(ctx, out, time, ["G4", "E4", "C4"], 0.14, { gain: 0.17, dur: 0.35 });
    },
    final(ctx, out, time) {
      for (const at of [0, 0.5]) {
        tone(ctx, out, time + at, "A3", { type: "sine", gain: 0.15, attack: 0.25, dur: 0.6 });
        tone(ctx, out, time + at, "E4", { type: "sine", gain: 0.1, attack: 0.25, dur: 0.6 });
      }
    },
    round_won(ctx, out, time) {
      run(ctx, out, time, ["C4", "E4", "G4", "C5"], 0.09, { gain: 0.2, dur: 0.3 });
      for (const name of ["C5", "E5", "G5"]) tone(ctx, out, time + 0.4, name, { gain: 0.1, dur: 0.9 });
    },
    game_won(ctx, out, time) {
      run(ctx, out, time, ["C4", "E4", "G4", "C5", "E5", "G5", "C6"], 0.08, { gain: 0.2, dur: 0.3 });
      for (const name of ["C5", "E5", "G5", "C6"]) tone(ctx, out, time + 0.65, name, { gain: 0.1, dur: 1.4 });
    },
  };

  stingers.badge = stingers.round_won; // A badge earned: the same sound (owner, 2026-12-03).

  return {
    bpm: BPM, layers, countdown, stingers, inKey,
    notesUsed: () => Object.values(N),
  };
});
