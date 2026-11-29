// Confetti and the wrong-guess shake (owner, 2026-11-28), plain JS on a
// canvas: no package. A small burst for winning a round in Race or beating
// your best round in Team up; a bigger one for winning the game (or
// finishing it together in Team up). Coral, gold and ivory.
//
// Reduced motion (the system setting): no confetti and no shake; a short
// highlight instead. The card flip is never touched.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.meYouConfetti = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const COLOURS = ["#FF4C61", "#FFC857", "#FFF7EC"];
  const SIZES = { small: 60, big: 160 };
  const GRAVITY = 0.15; // Pixels per 60th of a second, per 60th of a second.
  const LIFE = 2500; // Milliseconds, by the clock: the same on a slow phone and a fast one.
  const FRAME = 1000 / 60; // The speeds are per 60th of a second.

  // Pieces bursting up and out from a point, in the three colours.
  function makePieces(size, { x, y, random = Math.random }) {
    const count = SIZES[size] || SIZES.small;
    const pieces = [];
    for (let i = 0; i < count; i++) {
      const angle = -Math.PI / 2 + (random() - 0.5) * Math.PI * 0.9;
      const speed = (size === "big" ? 7 : 5) + random() * 5;
      pieces.push({
        x, y,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed,
        w: 5 + random() * 5,
        h: 3 + random() * 4,
        spin: (random() - 0.5) * 0.4,
        turn: random() * Math.PI,
        colour: COLOURS[i % COLOURS.length],
        age: 0,
      });
    }
    return pieces;
  }

  // `ms` later: fall, drift, spin, age; pieces past their life go.
  function step(pieces, ms) {
    const k = ms / FRAME;
    for (const p of pieces) {
      p.vy += GRAVITY * k;
      p.vx *= 0.99 ** k;
      p.x += p.vx * k;
      p.y += p.vy * k;
      p.turn += p.spin * k;
      p.age += ms;
    }
    return pieces.filter((p) => p.age < LIFE);
  }

  function prefersReducedMotion(win) {
    try {
      return Boolean(win && win.matchMedia && win.matchMedia("(prefers-reduced-motion: reduce)").matches);
    } catch (e) {
      return false;
    }
  }

  // A burst on a full-page canvas that removes itself when done. With
  // reduced motion, `highlight` gets a short highlight instead; returns
  // which of the two happened.
  function burst(size, { win = typeof window !== "undefined" ? window : null, highlight = null,
    random = Math.random } = {}) {
    if (!win || !win.document) return "none";
    if (prefersReducedMotion(win)) {
      flash(highlight, win);
      return "highlight";
    }
    const doc = win.document;
    const canvas = doc.createElement("canvas");
    canvas.setAttribute("aria-hidden", "true");
    canvas.style.cssText = "position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:1000";
    const ratio = win.devicePixelRatio || 1;
    canvas.width = Math.round(win.innerWidth * ratio);
    canvas.height = Math.round(win.innerHeight * ratio);
    doc.body.appendChild(canvas);
    const ctx = canvas.getContext("2d");
    if (ctx && ctx.scale) ctx.scale(ratio, ratio);
    let pieces = makePieces(size, { x: win.innerWidth / 2, y: win.innerHeight * 0.45, random });
    // 2.5 s from the moment it's called, by the page's clock (the frames'
    // own timestamps are on the same clock).
    let last = win.performance && win.performance.now ? win.performance.now() : null;
    function frame(now) {
      pieces = step(pieces, last === null ? 0 : now - last);
      last = now;
      if (!ctx || !pieces.length) {
        canvas.remove();
        return;
      }
      ctx.clearRect(0, 0, win.innerWidth, win.innerHeight);
      for (const p of pieces) {
        ctx.save();
        ctx.globalAlpha = Math.min(1, (LIFE - p.age) / 500); // Fades over the last half second.
        ctx.translate(p.x, p.y);
        ctx.rotate(p.turn);
        ctx.fillStyle = p.colour;
        ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
        ctx.restore();
      }
      win.requestAnimationFrame(frame);
    }
    win.requestAnimationFrame(frame);
    return "confetti";
  }

  // A short highlight: the reduced-motion stand-in for confetti and shakes.
  function flash(el, win) {
    if (!el) return;
    el.classList.remove("emoji-flash");
    void el.offsetWidth; // Restart it if it's already running.
    el.classList.add("emoji-flash");
    (win || {}).setTimeout && win.setTimeout(() => el.classList.remove("emoji-flash"), 700);
  }

  // A wrong guess: the box shakes (or, with reduced motion, flashes), and a
  // phone that can (Android) gives the existing short pulse.
  function wrongGuess(el, { win = typeof window !== "undefined" ? window : null, pulse = () => {} } = {}) {
    pulse();
    if (!el) return "none";
    if (prefersReducedMotion(win)) {
      flash(el, win);
      return "highlight";
    }
    el.classList.remove("emoji-shake");
    void el.offsetWidth;
    el.classList.add("emoji-shake");
    if (win && win.setTimeout) win.setTimeout(() => el.classList.remove("emoji-shake"), 450);
    return "shake";
  }

  return { COLOURS, SIZES, LIFE, makePieces, step, burst, wrongGuess, prefersReducedMotion };
});
