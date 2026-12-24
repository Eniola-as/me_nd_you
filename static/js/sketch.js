// The drawing pad and the playback for Draw & Guess (static/js/own-pace.js).
// A drawing is its pen strokes, {c: colour, w: width, p: points}, each point
// four hex digits, x and y from 0 to 255 (play.games.draw_guess checks them).
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else window.sketch = factory();
})(typeof self !== "undefined" ? self : this, function () {
  const PAPER = "#fff7ec";
  const COLOURS = ["#25213d", "#de3148", "#2f7fd1", "#2e9e5b", "#e0a100", "#8a5a3c", PAPER];
  const NAMES = ["Black", "Red", "Blue", "Green", "Yellow", "Brown"];
  const RUBBER = 6;
  const WIDTHS = [3, 7, 16];

  const hex = (n) => Math.max(0, Math.min(255, Math.round(n))).toString(16).padStart(2, "0");
  const encode = (points) => points.map(([x, y]) => hex(x) + hex(y)).join("");
  function decode(text) {
    const points = [];
    for (let i = 0; i < text.length; i += 4) points.push([parseInt(text.slice(i, i + 2), 16), parseInt(text.slice(i + 2, i + 4), 16)]);
    return points;
  }

  // Leaves out points that change nothing you could see (Ramer-Douglas-Peucker).
  function simplify(points, slack = 0.8) {
    if (points.length < 3) return points;
    const keep = new Set([0, points.length - 1]);
    const spans = [[0, points.length - 1]];
    while (spans.length) {
      const [from, to] = spans.pop();
      const [ax, ay] = points[from];
      const [bx, by] = points[to];
      const long = Math.hypot(bx - ax, by - ay);
      let worst = slack;
      let at = -1;
      for (let i = from + 1; i < to; i += 1) {
        const [x, y] = points[i];
        const off = long ? Math.abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / long : Math.hypot(x - ax, y - ay);
        if (off > worst) [worst, at] = [off, i];
      }
      if (at > 0) {
        keep.add(at);
        spans.push([from, at], [at, to]);
      }
    }
    return points.filter((_, i) => keep.has(i));
  }

  const count = (strokes) => strokes.reduce((sum, stroke) => sum + stroke.p.length / 4, 0);

  // One line through the points, rounded at each: `upTo` of them.
  function line(pen, points, colour, width, upTo = points.length) {
    const scale = pen.canvas.width / 256;
    const at = ([x, y]) => [(x + 0.5) * scale, (y + 0.5) * scale];
    const some = points.slice(0, upTo).map(at);
    if (!some.length) return;
    pen.strokeStyle = pen.fillStyle = COLOURS[colour];
    pen.lineWidth = WIDTHS[width] * scale;
    pen.lineCap = pen.lineJoin = "round";
    pen.beginPath();
    if (some.length === 1) {
      pen.arc(some[0][0], some[0][1], pen.lineWidth / 2, 0, 2 * Math.PI);
      pen.fill();
      return;
    }
    pen.moveTo(...some[0]);
    for (let i = 1; i < some.length - 1; i += 1) {
      pen.quadraticCurveTo(...some[i], (some[i][0] + some[i + 1][0]) / 2, (some[i][1] + some[i + 1][1]) / 2);
    }
    pen.lineTo(...some[some.length - 1]);
    pen.stroke();
  }

  function wipe(pen) {
    pen.fillStyle = PAPER;
    pen.fillRect(0, 0, pen.canvas.width, pen.canvas.height);
  }

  function paper(doc, label, side = 640) {
    const canvas = doc.createElement("canvas");
    canvas.width = canvas.height = side;
    canvas.className = "own-paper";
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", label);
    wipe(canvas.getContext("2d"));
    return canvas;
  }

  function show(canvas, strokes) {
    const pen = canvas.getContext("2d");
    wipe(pen);
    strokes.forEach((stroke) => line(pen, decode(stroke.p), stroke.c, stroke.w));
  }

  // How many points to have drawn after `ms`: the whole drawing in 1.5 to 6 seconds.
  const lasts = (points) => Math.max(1500, Math.min(6000, points * 12));

  // Draws it again the way it was drawn. Returns a function that stops it.
  function play(canvas, strokes, win) {
    const lines = strokes.map((stroke) => ({ ...stroke, points: decode(stroke.p) }));
    const all = count(strokes);
    const pen = canvas.getContext("2d");
    let began = null;
    let frame = 0;
    const step = (now) => {
      if (began === null) began = now;
      let left = Math.ceil((all * (now - began)) / lasts(all));
      const over = left >= all;
      wipe(pen);
      for (const each of lines) {
        if (left <= 0 && !over) break;
        line(pen, each.points, each.c, each.w, over ? undefined : left);
        left -= each.points.length;
      }
      if (!over) frame = win.requestAnimationFrame(step);
    };
    frame = win.requestAnimationFrame(step);
    return () => win.cancelAnimationFrame(frame);
  }

  // A pad to draw on. `limits` are the server's; `changed` hears of every line.
  function pad(doc, label, limits, changed) {
    const canvas = paper(doc, label);
    canvas.classList.add("own-pad");
    const pen = canvas.getContext("2d");
    let strokes = [];
    const before = []; // What Undo goes back to, Clear included.
    let now = null;
    const tool = { colour: 0, thick: false, rubber: false };
    const full = () => strokes.length >= limits.strokes || count(strokes) >= limits.points;
    const place = (event) => {
      const box = canvas.getBoundingClientRect();
      return [((event.clientX - box.left) / box.width) * 256 - 0.5, ((event.clientY - box.top) / box.height) * 256 - 0.5]
        .map((n) => Math.max(0, Math.min(255, n)));
    };
    const redraw = () => show(canvas, strokes);
    const set = (next) => { before.push(strokes); strokes = next; redraw(); changed(api); };
    canvas.addEventListener("pointerdown", (event) => {
      if (now || !event.isPrimary || (event.pointerType === "mouse" && event.button !== 0)) return;
      if (full()) { changed(api); return; }
      event.preventDefault();
      canvas.setPointerCapture(event.pointerId);
      now = { id: event.pointerId, c: tool.rubber ? RUBBER : tool.colour, w: tool.rubber ? 2 : tool.thick ? 1 : 0, points: [place(event)] };
      line(pen, now.points, now.c, now.w);
    });
    canvas.addEventListener("pointermove", (event) => {
      if (!now || event.pointerId !== now.id) return;
      const more = event.getCoalescedEvents ? event.getCoalescedEvents() : [];
      for (const each of more.length ? more : [event]) now.points.push(place(each));
      line(pen, now.points.slice(-4), now.c, now.w);
    });
    const end = (event) => {
      if (!now || event.pointerId !== now.id) return;
      const { c, w, points } = now;
      now = null;
      const kept = simplify(points).slice(0, Math.max(1, limits.points - count(strokes)));
      set([...strokes, { c, w, p: encode(kept) }]);
    };
    canvas.addEventListener("pointerup", end);
    canvas.addEventListener("pointercancel", end);
    const api = {
      canvas, tool, full,
      strokes: () => strokes,
      canUndo: () => before.length > 0,
      undo() { if (before.length) { strokes = before.pop(); redraw(); changed(api); } },
      clear() { if (strokes.length) set([]); },
    };
    return api;
  }

  return { COLOURS, NAMES, encode, decode, simplify, count, lasts, paper, show, play, pad };
});
