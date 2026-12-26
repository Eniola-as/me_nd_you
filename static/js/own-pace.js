// Same Wavelength, Draw & Guess, Two Truths and a Lie, and Ayo
// (game/own_pace.html), on screens that look like Questions' and Who Knows
// Who Best's (game/play.html). The server (play.games) says which screen this
// player is on; `screen` turns its state into parts to draw, and `draw`
// makes them. Everything anyone typed is set as text, never as HTML.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    const api = factory();
    window.ownPace = api;
    document.addEventListener("DOMContentLoaded", () => api.run(document, window));
  }
})(typeof self !== "undefined" ? self : this, function () {
  const STARS = (n) => "★★★☆☆☆".slice(3 - n, 6 - n);

  function newsLine(news) {
    if (!news) return "";
    return [news.title ? `New title: ${news.title}` : "", ...(news.badges || []).map((b) => `New badge: ${b}`)]
      .filter(Boolean).join(" · ");
  }

  // The two of you (static/js/play-seats.js): a line each, and "now" on whoever has something to do.
  const who = (you, youTone, partner, partnerTone) => ({ you: { line: you, tone: youTone }, partner: { line: partner, tone: partnerTone } });
  const points = (n) => `${n} point${n === 1 ? "" : "s"}`;

  // Same Wavelength.
  function wave(s, partner) {
    const top = { where: "", score: "" };
    if (s.screen === "choose") {
      return { ...top, title: "Same Wavelength", parts: [
        { p: `Ten prompts. Say what you think ${partner} will say. Every match is a point for the two of you.` },
        { p: "Play together, or answer all ten now and see the matches later." },
      ], buttons: [{ label: "Start", act: ["start"] }] };
    }
    const c = s.current;
    top.score = `${s.score} match${s.score === 1 ? "" : "es"}`;
    const theirs = `${s.partner_answered || 0} of ${s.total} sent`;
    top.seats = s.screen === "waiting" ? who("All sent", "done", theirs, "now")
      : who(s.screen === "answer" ? "Your turn" : "Sent", s.screen === "answer" ? "now" : "done", theirs, s.partner_answered ? "done" : "");
    const lastGame = s.last_game ? [{ p: "From your last game, before the new one." }] : [];
    if (s.screen === "answer") {
      return { ...top, where: `Prompt ${c.prompt + 1} of ${s.total}`, card: c.text, form: {
        label: `Your answer. ${partner} sees it once you've both answered.`, max: s.max_chars, button: "Send",
        act: (text) => ["answer", { prompt: c.prompt, text }] } };
    }
    if (s.screen === "reveal") {
      const boxes = [{ who: "You", text: c.my_answer }, { who: partner, text: c.partner_answer }];
      const asking = c.verdict === "close" && c.my_vote == null && c.matched !== false;
      const title = c.matched === true ? "Same wavelength!" : asking || c.matched === null ? "So close!" : "Not this time";
      const next = { label: "Next", act: ["next", { prompt: c.prompt }] };
      return { ...top, where: `Prompt ${c.prompt + 1} of ${s.total}`, card: c.text, title, boxes, celebrate: c.matched === true,
        friend: asking ? null : { label: "Ask a friend this one" },
        parts: [...lastGame, ...(asking ? [{ p: "Count it? You both have to agree." }]
          : c.matched === null ? [{ p: `You said it counts. It scores if ${partner} agrees.` }] : [])],
        two: asking ? [{ label: "Count it", act: ["vote", { prompt: c.prompt, count: true }] },
          { label: "Not this one", act: ["vote", { prompt: c.prompt, count: false }], secondary: true }] : null,
        buttons: asking ? [] : [next] };
    }
    if (s.screen === "waiting") {
      return { ...top, title: s.waiting_votes ? "Nearly there" : "All ten sent", nudge: true, parts: [
        { p: s.waiting_votes ? `A close one is waiting for ${partner} to say if it counts.`
          : `Now it's ${partner}'s turn. We'll show the matches as they answer.` },
      ],
        buttons: s.open_vote != null ? [{ label: "Don't count it, and finish", secondary: true,
          act: ["vote", { prompt: s.open_vote, count: false }] }] : [] };
    }
    return { ...top, seats: null, where: "", score: "", title: s.score >= 7 ? "One brain, two people" : s.score >= 4 ? "Getting close" : "Plenty to learn yet",
      big: `${s.score} of ${s.total}`, stars: STARS(s.stars || 0), celebrate: s.score >= 4,
      parts: [{ p: s.new_best ? "New best for the two of you!" : "" }, { p: newsLine(s.news) }],
      details: { label: "See every prompt", rows: (s.results || []).map((r) => ({
        text: `${r.text} You said ${r.my_answer}, ${partner} said ${r.partner_answer}.`, who: r.matched ? "✓" : "✗", good: r.matched })) },
      share: { game: "wave", n: s.score, of: s.total }, friend: { label: "Send a friend one to try" },
      buttons: [playAgain(s)] };
  }

  // The other person already started a new game: this end screen waited for you.
  function playAgain(s) {
    return s.last_game ? { label: "On to the new game", act: ["next"] } : { label: "Play again", act: ["new_game"] };
  }

  // Two Truths and a Lie. `page` is {writeAhead, round} while this player is
  // writing a later round's three, until the server has them.
  // In Draw & Guess `word` is the one being drawn, while it's still on offer.
  const writingAhead = (s, page) => Boolean(page.writeAhead || page.word) && s.phase === "playing" && s.written === page.round
    && (!page.word || s.offers.some((offer) => offer.key === page.word));
  function truths(s, partner, page = {}) {
    const c = s.current;
    const writing = s.screen === "write" || writingAhead(s, page);
    const top = { where: `Round ${s.number} of ${s.rounds}`, score: "",
      seats: who(points(s.my_score), writing || s.screen === "guess" ? "now" : "", points(s.partner_score), s.screen === "waiting" ? "now" : "") };
    if (s.screen === "choose") {
      return { where: "", score: "", title: "Two Truths and a Lie", parts: [
        { p: `Write three things about yourself: two true, one a lie. ${partner} has to catch the lie. Three rounds.` },
      ], buttons: [{ label: "Start", act: ["start"] }] };
    }
    if (writing) {
      const round = s.written;
      return { ...top, where: `Round ${round + 1} of ${s.rounds}`, card: "Three things about you",
        lead: `Two true, one a lie. Write your own, or load three and change what doesn't fit. ${partner} sees which is the lie only after guessing.`,
        write: { round, max: s.max_chars, button: `Send to ${partner}` } };
    }
    if (s.screen === "guess") {
      return { ...top, card: `Which one is ${partner}'s lie?`,
        picks: c.lines.map((text, i) => ({ text: text || "Hidden", hidden: !text, id: i })),
        pickAct: (pick) => ["guess", { round: c.round, pick }], hideAct: (line) => ["hide", { round: c.round, line }] };
    }
    if (s.screen === "reveal") {
      return { ...top, title: c.caught ? "You caught it!" : `${partner} fooled you`, celebrate: c.caught,
        rows: c.lines.map((text, i) => ({ text: text || "Hidden", who: i === c.lie ? "The lie" : "True", good: i !== c.lie, bad: i === c.lie })),
        parts: [{ p: s.last_game ? "From your last game, before the new one." : "" },
          { p: "Ask about the true ones. That's where the stories are." }],
        buttons: [{ label: "Next", act: ["next", { round: c.round }] }] };
    }
    if (s.screen === "waiting") {
      return { ...top, title: `Over to ${partner}`, nudge: true, parts: [{ p: "Your game is safe here until then." }],
        buttons: s.can_write_ahead ? [{ label: "Write my next three now", page: { writeAhead: true, round: s.written }, secondary: true }] : [] };
    }
    const title = s.winner === "you" ? "You win!" : s.winner === "partner" ? `${partner} wins!` : "It's a tie!";
    return { ...top, seats: null, where: "", title, big: `${s.my_score} : ${s.partner_score}`, celebrate: s.winner !== "partner",
      parts: [{ p: newsLine(s.news) }],
      details: { label: "How your lies did", rows: (s.results || []).map((r) => ({ text: r.lie, who: r.caught ? "Caught" : "Got away", good: !r.caught })) },
      share: { game: "truths", me: s.my_score, them: s.partner_score }, friend: { label: "Dare your friends to play" },
      buttons: [playAgain(s)] };
  }

  // Draw & Guess. While drawing, `page` is {word, round}: the word this player picked.
  const hidden = (c) => c.letters.map((n, i) => (i === 0 && c.first ? [c.first, ...Array(n - 1).fill("_")] : Array(n).fill("_")).join(" ")).join("   ");
  function tryLine(c) {
    const last = c.tried[c.tried.length - 1];
    const left = `${c.tries_left} ${c.tries_left === 1 ? "try" : "tries"} left`;
    return !last ? left : last.close ? `So close! One letter out. ${left}` : `Not that one. ${left}`;
  }
  // Your latest drawing, for a friend to guess: it goes out only from the sheet that says who can see it.
  const myDrawing = (drawn) => (drawn ? { label: "Let a friend guess your drawing", drawing: true } : { label: "Dare your friends to play" });
  // The drawing itself, or the clue written in place of one.
  const art = (c, label, play) => (c.clue ? { big: `\u201c${c.clue}\u201d` } : { paper: { strokes: c.strokes, label, play } });
  function drawing(s, partner, page = {}) {
    const drawingNow = s.screen === "write" || writingAhead(s, page);
    const top = { where: `Drawing ${s.number} of ${s.rounds}`, score: `${s.score} right so far`,
      seats: drawingNow ? who("Drawing", "now", "Waiting", "") : s.screen === "guess" ? who("Guessing", "now", "Drew this", "done")
        : s.screen === "waiting" ? who("Sent", "done", "Their turn", "now") : null };
    const c = s.current;
    if (s.screen === "choose") {
      return { where: "", score: "", title: "Draw & Guess", parts: [
        { p: `Pick a word, draw it, and ${partner} guesses what it is. Three drawings each, one score for the two of you.` },
        { p: "Draw together, or draw now and let them guess later." },
      ], buttons: [{ label: "Start", act: ["start"] }] };
    }
    if (drawingNow) {
      const round = s.written;
      const word = (s.offers || []).find((offer) => offer.key === page.word);
      if (!word) {
        return { ...top, where: `Drawing ${round + 1} of ${s.rounds}`, card: "Pick one to draw",
          choices: s.offers.map((offer) => ({ label: offer.text, page: { word: offer.key, round } })),
          parts: [{ p: `${partner} won't see the word until the guessing is done.` }], buttons: [] };
      }
      const back = { label: "Pick another word", page: { writeAhead: true, round } };
      if (page.clue) {
        return { ...top, where: `Drawing ${round + 1} of ${s.rounds}`, card: word.text, lead: "Describe it in a few words, without using the word.",
          form: { label: "Your clue", max: 60, button: `Send to ${partner}`, act: (clue) => ["sketch", { round, word: word.key, clue }] },
          buttons: [{ label: "Draw it instead", page: { word: word.key, round }, quiet: true }] };
      }
      return { ...top, where: `Drawing ${round + 1} of ${s.rounds}`, lead: `Draw: ${word.text}`,
        pad: { back: { ...back, ask: "Your drawing goes if you pick another word." },
          clue: { label: "Can't draw it? Write a clue", page: { word: word.key, round, clue: true }, ask: "Your drawing goes if you write a clue instead." },
          label: `Your drawing of ${word.text}`, limits: s.limits, button: `Send to ${partner}`,
          act: (strokes) => ["sketch", { round, word: word.key, strokes }] } };
    }
    if (s.screen === "guess") {
      return { ...top, title: c.clue ? `${partner}'s clue` : `What did ${partner} draw?`, ...art(c, `${partner}'s drawing`, true),
        live: { letters: hidden(c), line: tryLine(c), tried: c.tried },
        form: { label: "Your guess", max: s.max_chars, button: "Guess", again: true, act: (text) => ["guess", { round: c.round, text }] },
        buttons: [{ label: "Show me", act: ["show", { round: c.round }], secondary: true, ask: "This shows the word, and this drawing won't score." }] };
    }
    if (s.screen === "reveal") {
      return { ...top, small: c.solved ? "You got it!" : "It was", title: c.word, celebrate: c.solved,
        ...art(c, `${partner}'s drawing of ${c.word}`),
        parts: [{ p: s.last_game ? "From your last game, before the new one." : "" }],
        buttons: [{ label: "Next", act: ["next", { round: c.round }] }] };
    }
    if (s.screen === "waiting") {
      const w = s.watching;
      const said = w && w.tried.map((t) => t.text).join(", ");
      return { ...top, title: !w ? `Over to ${partner}` : w.solved ? `${partner} got it: ${w.word}` : w.over ? `${partner} didn't get ${w.word}` : `${partner} is guessing ${w.word}`,
        nudge: true, celebrate: Boolean(w && w.solved), ...(w ? art(w, `Your drawing of ${w.word}`) : {}),
        friend: w && w.strokes && w.strokes.length ? myDrawing(true) : null,
        parts: [{ p: said ? `${partner} said: ${said}` : "" }, { p: "Your game is safe here until then." }],
        buttons: s.can_write_ahead ? [{ label: "Draw my next one now", page: { writeAhead: true, round: s.written }, secondary: true }] : [] };
    }
    return { ...top, where: "", score: "", small: s.score === s.total ? "Perfect!" : s.score >= 3 ? "Nice drawing, you two" : "Modern art",
      big: `${s.score} of ${s.total}`, stars: STARS(s.stars || 0), celebrate: s.score >= 3,
      parts: [{ p: s.new_best ? "New best for the two of you!" : "" }, { p: newsLine(s.news) }],
      gallery: (s.results || []).map((r) => ({ strokes: r.strokes, word: r.word, label: `${r.yours ? "Your" : `${partner}'s`} drawing of ${r.word}`,
        clue: r.clue, line: r.solved ? "Guessed" : "Not guessed", guesses: r.guesses.filter((_, i) => !r.solved || i < r.guesses.length - 1).join(", ") })),
      share: { drawings: s.results, n: s.score, of: s.total }, friend: myDrawing((s.results || []).some((r) => r.yours && r.strokes && r.strokes.length)),
      buttons: [playAgain(s)] };
  }

  // Ayo: 0 to 5 are this player's holes, left to right; 6 to 11 the other's.
  const seeds = (n) => `${n} seed${n === 1 ? "" : "s"}`;
  // Why a move won: what its last seed made, and what the holes before it held.
  function why(last) {
    const [first, ...before] = last.amounts || [];
    if (!first) return "";
    const whose = last.by_you ? "Your" : "Their";
    const list = before.length > 1 ? `${before.slice(0, -1).join(", ")} and ${before[before.length - 1]}` : `${before[0]}`;
    return `${whose} last seed made ${first}${before.length ? `, and the hole${before.length > 1 ? "s" : ""} before it held ${list}` : ""}.`;
  }
  function ayo(s, partner) {
    const top = { where: "", score: "" };
    if (s.screen === "choose") {
      return { ...top, title: "Ayo", parts: [
        { p: "The old seed game. Sow your seeds round the board, and win the ones that land right." },
        { p: "Most seeds wins. Make a move whenever you like: it waits for you." },
      ], buttons: [{ label: "Start", act: ["start"] }] };
    }
    const last = s.last;
    const said = !last ? "" : last.by_you ? `You sowed ${seeds(last.path.length)}.`
      : `${partner} sowed ${seeds(last.path.length)}${last.gain ? ` and won ${last.gain}. ${why(last)}` : "."}`;
    const board = { pits: s.pits, playable: s.playable, last, partner, won: [s.my_score, s.partner_score], act: (pit) => ["sow", { pit }] };
    if (s.screen === "end") {
      const title = s.winner === "you" ? "You win!" : s.winner === "partner" ? `${partner} wins!` : "It's a tie!";
      return { ...top, title, big: `${s.my_score} : ${s.partner_score}`, celebrate: s.winner !== "partner",
        board: last ? board : null, parts: [{ p: said }, { p: newsLine(s.news) }],
        share: { game: "ayo", me: s.my_score, them: s.partner_score }, friend: { label: "Dare your friends to play" },
        buttons: [playAgain(s)] };
    }
    const won = s.screen !== "play" && last && last.by_you && last.gain;
    return { ...top, board, celebrate: false, nudge: s.screen !== "play",
      title: s.screen === "play" ? "Your move" : won ? `You won ${seeds(last.gain)}` : `${partner}'s move`,
      parts: s.screen === "play" ? [{ p: said }, { p: "Tap one of your glowing holes to pick up its seeds." }]
        : [{ p: won ? why(last) : said }, { p: `${won ? `It's ${partner}'s move now. ` : ""}Your game is safe here until then.` }],
      buttons: [{ label: "Give up this game", act: ["give_up"], quiet: true, ask: `${partner} wins this one if you give up.` }] };
  }

  // Where up to twelve seeds lie in a round hole, from its middle, in hundredths of its width.
  const ring = (n, r, turn) => Array.from({ length: n }, (_, i) => [Math.cos(turn + (i * 2 * Math.PI) / n) * r, Math.sin(turn + (i * 2 * Math.PI) / n) * r]);
  function lie(n) {
    const few = { 1: [[0, 0]], 2: [[-12, 3], [12, -3]], 3: [[-12, 9], [12, 8], [0, -12]], 4: [[-13, -12], [13, -13], [-12, 12], [13, 12]],
      5: [[-16, -14], [16, -14], [-16, 16], [16, 15], [0, 0]] };
    return few[n] || [[0, 0], ...ring(6, 21, 0.3), ...ring(5, 12, 0)].slice(0, n);
  }

  const GAMES = { wavelength: wave, two_truths: truths, ayo, draw_guess: drawing };
  function screen(game, state, names, page) {
    const partner = (names && names.partner) || "Your partner";
    return GAMES[game](state, partner, page);
  }

  function el(doc, tag, props = {}, ...children) {
    const node = doc.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key === "class") node.className = value;
      else if (key === "on") node.addEventListener(value[0], value[1]);
      else if (key in node) node[key] = value;
      else node.setAttribute(key, value);
    }
    node.append(...children.filter((c) => c !== null && c !== ""));
    return node;
  }

  // `tools`: {act, setPage, shareResult, sendLink, askFirst, win}.
  function draw(doc, view, tools) {
    const { act, setPage, shareResult, sendLink, askFirst, win } = tools;
    const button = (b) => el(doc, "button", { type: "button", class: b.quiet ? "link-button" : b.secondary ? "secondary" : "primary", textContent: b.label,
      on: ["click", () => (b.page ? setPage(b.page) : b.ask ? askFirst(b) : act(...b.act))] });
    const row = (r) => el(doc, "li", { class: r.good ? "is-right" : "" },
      el(doc, "span", { textContent: r.text }), el(doc, "span", { class: "mark", textContent: r.who }));
    const list = (rows) => el(doc, "ul", { class: "answer-box own-list" }, ...rows.map(row));
    const out = [];
    const moment = el(doc, "div", { class: "moment" });
    // Focused when the screen changes, so a keyboard or screen reader follows.
    const heading = (tag, text, cls) => (view.heading = el(doc, tag, { class: cls, textContent: text, tabIndex: -1 }));
    if (view.card) out.push(heading("h2", view.card, "own-card"));
    if (view.small) moment.append(el(doc, "h3", { textContent: view.small }));
    if (view.title) moment.append(heading("h2", view.title, ""));
    if (view.big) moment.append(el(doc, "p", { class: "own-big", textContent: view.big }));
    if (view.stars) moment.append(el(doc, "p", { class: "stars", textContent: view.stars }));
    if (view.lead) moment.append(el(doc, "p", { class: "own-lead", textContent: view.lead }));
    if (view.paper) {
      const { strokes, label, play } = view.paper;
      const canvas = win.sketch.paper(doc, label);
      const still = win.matchMedia && win.matchMedia("(prefers-reduced-motion: reduce)").matches;
      let stop = () => {};
      const again = () => { stop(); stop = win.sketch.play(canvas, strokes, win); };
      if (play && !still) again();
      else win.sketch.show(canvas, strokes);
      moment.append(canvas);
      if (play) moment.append(el(doc, "button", { type: "button", class: "link-button", textContent: "Watch it again", on: ["click", again] }));
    }
    if (view.live) {
      view.parts = [...(view.parts || [])];
      moment.append(el(doc, "p", { id: "own-letters", class: "own-letters" }), el(doc, "p", { id: "own-try", class: "own-lead", role: "status" }),
        el(doc, "ul", { id: "own-tried", class: "own-tried", "aria-label": "Guesses so far" }));
    }
    if (view.board) {
      const { pits, playable, last, partner, won, act: sow } = view.board;
      const pit = (i) => {
        const mine = i < 6;
        const step = last ? last.path.lastIndexOf(i) : -1;
        const mark = `${last && last.taken.includes(i) ? " won" : ""}${last && last.pit === i ? " from" : ""}`;
        const node = el(doc, mine ? "button" : "div", { class: `ayo-pit${mark}`, ...(mine
          ? { type: "button", disabled: !playable.includes(i), on: ["click", () => act(...sow(i))] } : { role: "img" }),
          "aria-label": `${mine ? "Your" : `${partner}'s`} hole ${mine ? i + 1 : i - 5}: ${seeds(pits[i])}` });
        const spots = lie(Math.min(pits[i], 12));
        const hole = el(doc, "span", { class: "ayo-hole", "aria-hidden": "true" }, ...spots.map(([x, y], n) => {
          const seed = el(doc, "i", { class: step >= 0 && n === spots.length - 1 ? "sown" : "" });
          // Never quite the same twice, but the same each time this board is drawn.
          const turn = (i * 53 + n * 97) % 180;
          for (const [name, value] of [["--x", `${50 + x + (turn % 5) - 2}%`], ["--y", `${50 + y + (turn % 7) / 2 - 1.5}%`], ["--turn", `${turn}deg`],
            ["--step", String(Math.min(step, 30))]]) seed.style.setProperty(name, value);
          return seed;
        }));
        node.append(hole, el(doc, "b", { textContent: String(pits[i]), "aria-hidden": "true" }));
        return node;
      };
      const side = (name, n) => el(doc, "p", { class: "ayo-side" }, el(doc, "span", { textContent: name }), el(doc, "b", { textContent: `${seeds(n)} won` }));
      out.push(el(doc, "div", { class: "own-board" }, side(partner, won[1]),
        el(doc, "div", { class: "ayo-board", role: "group", "aria-label": "The board" },
          el(doc, "div", { class: "ayo-row theirs" }, ...[11, 10, 9, 8, 7, 6].map(pit)),
          el(doc, "div", { class: "ayo-row mine" }, ...[0, 1, 2, 3, 4, 5].map(pit))),
        side("You", won[0])));
    }
    for (const box of view.boxes || []) {
      moment.append(el(doc, "div", { class: "answer-box" }, el(doc, "h3", { textContent: box.who }), el(doc, "p", { textContent: box.text })));
    }
    if (view.rows) moment.append(list(view.rows));
    for (const part of view.parts || []) if (part.p) moment.append(el(doc, "p", { class: "own-lead", textContent: part.p }));
    if (view.gallery && view.gallery.length) {
      moment.append(el(doc, "div", { class: "own-gallery" }, ...view.gallery.map((g) => {
        const canvas = g.clue ? el(doc, "blockquote", { textContent: g.clue }) : win.sketch.paper(doc, g.label, 320);
        if (!g.clue) win.sketch.show(canvas, g.strokes);
        return el(doc, "figure", {}, canvas, el(doc, "figcaption", {}, el(doc, "strong", { textContent: g.word }),
          el(doc, "small", { textContent: g.line }), g.guesses ? el(doc, "small", { textContent: `Also tried: ${g.guesses}` }) : ""));
      })));
    }
    // A screen with something to do starts at the top; a moment sits in the middle.
    if (view.card || view.form || view.paper || view.board) moment.className = "moment is-top";
    if (moment.childNodes.length) out.push(moment);
    if (view.choices) {
      out.push(el(doc, "div", { class: "own-choices" }, ...view.choices.map((c) => button({ ...c, secondary: true }))));
    }
    if (view.pad) out.push(...padParts(doc, tools, view.pad));
    if (view.form) {
      const input = el(doc, "input", { type: "text", id: "own-answer", maxLength: view.form.max, autocomplete: "off", enterKeyHint: "send", required: true });
      const form = el(doc, "form", {}, el(doc, "label", { htmlFor: "own-answer", textContent: view.form.label }),
        el(doc, "div", { class: "answer-row" }, input, el(doc, "button", { type: "submit", class: "primary", textContent: view.form.button })));
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        const text = input.value.trim();
        if (!text) return;
        act(...view.form.act(text));
        if (view.form.again) input.value = ""; // The next guess goes in the same box.
      });
      out.push(form);
      view.focus = input;
    }
    if (view.write) {
      let lie = null;
      const ideas = (win && win.truthIdeas) || [];
      const ours = [false, false, false]; // A ready-made line, not their own words.
      const inputs = [0, 1, 2].map((i) => el(doc, "textarea", { rows: 2, maxLength: view.write.max, autocomplete: "off",
        placeholder: ["Something true", "Something else true", "And a lie, in any order"][i], "aria-label": `Thing ${i + 1}` }));
      const lies = inputs.map((_, i) => el(doc, "button", { type: "button", class: "own-lie", textContent: "This one's the lie", "aria-pressed": "false", "aria-label": `This one's the lie: thing ${i + 1}` }));
      const send = el(doc, "button", { type: "button", class: "primary", textContent: view.write.button, disabled: true });
      const text = (x) => x.value.replace(/\s+/g, " ").trim();
      const mark = (at) => {
        lie = at;
        lies.forEach((other, j) => other.setAttribute("aria-pressed", String(j === at)));
        check();
      };
      const check = () => { send.disabled = lie === null || inputs.some((x) => !text(x)); };
      // A line nobody has seen yet, on any of the three.
      const seen = new Set();
      const fresh = () => {
        const taken = new Set(inputs.map(text));
        let left = ideas.filter((x) => !seen.has(x) && !taken.has(x));
        if (!left.length) { seen.clear(); left = ideas.filter((x) => !taken.has(x)); }
        const idea = left[Math.floor(Math.random() * left.length)];
        seen.add(idea);
        return idea;
      };
      const load = (i) => {
        inputs[i].value = fresh();
        ours[i] = true;
        if (lie === i) mark(null); // A new line: they say again which is the lie.
        else check();
      };
      const three = el(doc, "button", { type: "button", class: "secondary own-load", textContent: "Give me three",
        on: ["click", () => {
          // Words they typed stay. Only empty boxes and ready-made lines change.
          inputs.forEach((x, i) => { if (!text(x) || ours[i]) load(i); });
          three.textContent = "Three new ones";
        }] });
      lies.forEach((b, i) => b.addEventListener("click", () => mark(i)));
      inputs.forEach((x, i) => {
        x.addEventListener("input", () => { ours[i] = ideas.includes(text(x)); check(); });
        x.addEventListener("keydown", (event) => { if (event.key === "Enter") event.preventDefault(); });
      });
      send.addEventListener("click", () => act("write", { round: view.write.round, lines: inputs.map(text), lie }));
      if (ideas.length > 3) out.push(three);
      out.push(...inputs.map((x, i) => el(doc, "div", { class: "own-line" }, x,
        ideas.length > 3 ? el(doc, "button", { type: "button", class: "own-swap", "aria-label": `Swap thing ${i + 1} for another`, textContent: "Swap", on: ["click", () => load(i)] }) : null,
        lies[i])), el(doc, "div", { class: "own-actions" }, send));
    }
    if (view.picks) {
      let pick = null;
      const lock = el(doc, "button", { type: "button", class: "primary", textContent: "Lock it in", disabled: true, on: ["click", () => act(...view.pickAct(pick))] });
      const options = view.picks.map((p) => el(doc, "button", { type: "button", class: "own-pick", textContent: p.text, "aria-pressed": "false",
        on: ["click", () => {
          pick = p.id;
          options.forEach((o, i) => o.setAttribute("aria-pressed", String(view.picks[i].id === pick)));
          lock.disabled = false;
        }] }));
      const hide = el(doc, "details", {}, el(doc, "summary", { class: "help-text", textContent: "Hide one of these" }),
        ...view.picks.filter((p) => !p.hidden).map((p) => el(doc, "button", { type: "button", class: "own-pick", textContent: `Hide: ${p.text}`,
          on: ["click", () => act(...view.hideAct(p.id))] })));
      out.push(...options, hide, el(doc, "div", { class: "own-actions" }, lock));
    }
    if (view.details && view.details.rows.length) {
      out.push(el(doc, "details", {}, el(doc, "summary", { textContent: view.details.label }), list(view.details.rows)));
    }
    const actions = el(doc, "div", { class: "own-actions" });
    if (view.two) actions.append(el(doc, "div", { class: "own-two" }, ...view.two.map(button)));
    actions.append(...(view.buttons || []).map(button));
    if (view.share && shareResult) actions.append(el(doc, "button", { type: "button", class: "secondary", textContent: "Post it to your story", on: ["click", () => shareResult(view.share)] }));
    if (view.nudge && sendLink) actions.append(el(doc, "button", { type: "button", class: "secondary", textContent: "Nudge them on WhatsApp", on: ["click", () => sendLink({ nudge: true })] }));
    if (view.friend && sendLink) actions.append(el(doc, "button", { type: "button", class: "link-button", textContent: view.friend.label, on: ["click", () => sendLink(view.friend)] }));
    if (actions.childNodes.length) out.push(actions);
    return out;
  }

  // The pad, its colours and what goes with it.
  function padParts(doc, { act, setPage, askFirst, win }, { label, limits, button, back, clue, act: send }) {
    const { COLOURS, NAMES, pad: makePad } = win.sketch;
    const go = el(doc, "button", { type: "button", class: "primary", textContent: button, disabled: true });
    const line = el(doc, "p", { class: "own-lead", role: "status" });
    const undo = el(doc, "button", { type: "button", textContent: "Undo", disabled: true });
    const clear = el(doc, "button", { type: "button", textContent: "Clear", disabled: true });
    const pad = makePad(doc, label, limits, (p) => {
      go.disabled = clear.disabled = !p.strokes().length;
      undo.disabled = !p.canUndo();
      line.textContent = p.full() ? "That's all the ink for this one. Undo a line to add another." : "";
    });
    const thick = el(doc, "button", { type: "button", textContent: "Thick", "aria-pressed": "false" });
    const rubber = el(doc, "button", { type: "button", textContent: "Rubber", "aria-pressed": "false" });
    const colours = NAMES.map((name, i) => el(doc, "button", { type: "button", class: "own-colour", "aria-label": name, "aria-pressed": String(i === 0) }));
    const pressed = () => {
      colours.forEach((b, i) => b.setAttribute("aria-pressed", String(!pad.tool.rubber && pad.tool.colour === i)));
      thick.setAttribute("aria-pressed", String(pad.tool.thick));
      rubber.setAttribute("aria-pressed", String(pad.tool.rubber));
    };
    colours.forEach((b, i) => {
      b.style.setProperty("--ink", COLOURS[i]);
      b.addEventListener("click", () => { Object.assign(pad.tool, { colour: i, rubber: false }); pressed(); });
    });
    thick.addEventListener("click", () => { pad.tool.thick = !pad.tool.thick; pressed(); });
    rubber.addEventListener("click", () => { pad.tool.rubber = !pad.tool.rubber; pressed(); });
    undo.addEventListener("click", () => pad.undo());
    clear.addEventListener("click", () => pad.clear());
    go.addEventListener("click", () => act(...send(pad.strokes())));
    const other = el(doc, "button", { type: "button", class: "link-button", textContent: back.label,
      on: ["click", () => (pad.strokes().length ? askFirst(back) : setPage(back.page))] });
    const words = el(doc, "button", { type: "button", class: "link-button", textContent: clue.label,
      on: ["click", () => (pad.strokes().length ? askFirst(clue) : setPage(clue.page))] });
    return [pad.canvas, el(doc, "div", { class: "own-colours", role: "group", "aria-label": "Colour" }, ...colours),
      el(doc, "div", { class: "own-tools" }, thick, rubber, undo, clear), line, el(doc, "div", { class: "own-actions" }, go, words, other)];
  }

  // The parts of a guessing screen that change with each try, in place, so
  // the drawing isn't started again and the keyboard stays up.
  function refresh(doc, { letters, line, tried }) {
    doc.getElementById("own-letters").textContent = letters;
    doc.getElementById("own-letters").setAttribute("aria-label", `The word: ${letters.split("   ").map((w) => `${w.split(" ").length} letters${w[0] === "_" ? "" : `, starting with ${w[0]}`}`).join(", ")}`);
    doc.getElementById("own-try").textContent = line;
    doc.getElementById("own-tried").replaceChildren(...tried.map((t) => el(doc, "li", { class: t.close ? "close" : "", textContent: t.text })));
  }

  // What decides whether the screen is drawn again. A form being written on
  // stays as it is when the other plays: what's typed is never lost.
  function sameScreen(s, page) {
    if (writingAhead(s, page)) return `writing ${page.round} ${page.word || ""} ${page.clue || ""}`;
    if (s.screen === "guess" && s.current.strokes) return `guessing ${s.current.round} ${s.last_game || ""} ${s.current.clue || s.current.strokes[0].p}`;
    return JSON.stringify([s.screen, s.current, s.number, page, s.last_game, s.pits, s.playable, s.open_vote, s.written,
      s.screen === "waiting" ? [s.partner_answered, s.watching] : null]);
  }

  const KEEP_TRYING = 20000;
  function run(doc, win) {
    const box = doc.getElementById("own-screen");
    if (!box) return;
    const game = box.dataset.game;
    const ideas = doc.getElementById("truth-ideas");
    if (ideas) win.truthIdeas = JSON.parse(ideas.textContent);
    const feedback = doc.getElementById("own-feedback");
    const line = (text, retry) => {
      doc.getElementById("connection-text").textContent = text;
      doc.getElementById("connectionRetry").hidden = !retry;
      doc.getElementById("connection-line").hidden = !text;
    };
    let message = null;
    let page = {};
    let shown = null;
    let sent = null; // The last action: sent again if the other acted at that very moment.
    const act = (action, payload, tries = 0) => {
      feedback.textContent = "";
      const at = room.version;
      if (action === "answer" || action === "write") { drafts[draftKey] = null; boxes().forEach((input) => { input.dataset.sent = "1"; }); }
      sent = { id: room.act(action, payload), action, payload, at, tries, stale: false };
    };
    // What's being typed comes back when its question does: a reveal that
    // arrives in the middle never costs anyone their words.
    const drafts = {};
    let draftKey = null;
    const boxes = () => [...box.querySelectorAll("input[type=text], .own-line textarea")];
    function keepDrafts() {
      const typed = boxes().filter((input) => !input.dataset.sent).map((input) => input.value);
      if (draftKey !== null && typed.some(Boolean)) drafts[draftKey] = typed;
    }
    function restoreDrafts() {
      const typed = drafts[draftKey];
      if (typed) boxes().forEach((input, i) => { input.value = typed[i] || ""; input.dispatchEvent(new Event("input")); });
    }
    // Push alerts can still be turned on here (Settings has the button).
    const canAskForAlerts = () => "Notification" in win && win.Notification.permission === "default";
    const question = doc.getElementById("own-ask");
    let answerYes = null;
    function askFirst(b) {
      doc.getElementById("own-ask-text").textContent = b.ask;
      doc.getElementById("own-ask-yes").textContent = b.label;
      answerYes = () => (b.page ? setPage(b.page) : act(...b.act));
      question.showModal();
    }
    doc.getElementById("own-ask-no").addEventListener("click", () => question.close());
    doc.getElementById("own-ask-yes").addEventListener("click", () => { question.close(); answerYes(); });
    const setPage = (next) => { page = next; show(); };
    const again = () => {
      if (sent.tries < 3) act(sent.action, sent.payload, sent.tries + 1);
    };
    function show() {
      const view = screen(game, message.state, message.names, page);
      doc.getElementById("own-where").textContent = view.where;
      doc.getElementById("own-score").textContent = view.score;
      doc.getElementById("own-top").hidden = !view.where && !view.score;
      if (view.seats) win.playSeats.draw(doc, view.seats, (message.names && message.names.partner) || "Your partner");
      else doc.getElementById("seats").hidden = true;
      const here = sameScreen(message.state, page);
      if (here === shown && view.live) refresh(doc, view.live);
      if (here === shown) return; // Nothing changed for this player: keep what's being typed.
      const first = shown === null;
      keepDrafts();
      shown = here;
      draftKey = `${message.state.number}:${view.form ? (message.state.current ? message.state.current.prompt ?? message.state.current.round : `clue${page.round}`) : view.write ? view.write.round : ""}`;
      box.replaceChildren(...draw(doc, view, { act, setPage, askFirst, win,
        sendLink: win.shareLink && ((what) => win.shareLink.open(win, { mode: doc.body.dataset.ownPace, partner: message.names && message.names.partner, ...what })),
        shareResult: win.story && ((share) => win.story.open(win, { friends: "friends" in doc.body.dataset,
          ...(share.drawings ? win.story.fromDrawings(share.drawings, share.n, share.of) : share) })) }));
      if (view.live) refresh(doc, view.live);
      restoreDrafts();
      doc.getElementById("own-nudge").hidden = !(view.nudge && canAskForAlerts());
      const at = view.focus || view.heading;
      if (at && !first) at.focus({ preventScroll: true });
      if (view.celebrate && !first) {
        if (win.meYouFeedback) win.meYouFeedback.pulse();
        if (win.meYouConfetti) win.meYouConfetti.burst(message.state.screen === "end" ? "big" : "small", { highlight: box });
        if (message.state.screen === "end") win.dispatchEvent(new Event("meyou:round-end"));
      }
    }
    const room = win.createRoomClient({
      url: `${win.location.protocol === "https:" ? "wss:" : "ws:"}//${win.location.host}${box.dataset.ws}`,
      onState(next) {
        message = next;
        // Still writing ahead: the form stays, whatever the other did meanwhile.
        if (!writingAhead(next.state, page)) page = {};
        else if (next.state.screen === "guess") {
          feedback.textContent = `${(next.names && next.names.partner) || "They"} played. Finish this one first: theirs is waiting for you.`;
        }
        show();
        if (sent && sent.stale) again();
        else if (sent && sent.lost) {
          sent.lost = false;
          if (room.version === sent.at) again(); // The connection went before it arrived.
        }
      },
      onDrop: () => {
        if (sent && room.version === sent.at) sent.lost = true;
        line("Reconnecting…", false);
      },
      onGiveUp: () => line("You're offline. Your game is safe.", true),
      onOpen: () => line("", false),
      onError(error) {
        if (error.reason === "stale" && sent && error.requestId === sent.id) {
          if (room.version > sent.at) again();
          else sent.stale = true; // The newer state is on its way.
        } else feedback.textContent = error.detail || "That didn't work. Please try again.";
      },
    });
    doc.getElementById("connectionRetry").addEventListener("click", () => { line("Reconnecting…", false); room.retry(); });
    win.addEventListener("online", () => room.retry());
    // On a weak network: keep trying quietly while the page is on screen.
    win.setInterval(() => { if (doc.visibilityState === "visible") room.retry(); }, KEEP_TRYING);
    let storage = null;
    try { storage = win.localStorage; } catch (e) { /* Blocked: the steps show again next time. */ }
    const openHowTo = win.howTo.setUp(doc, doc.body.dataset.ownPace, storage);
    const menu = doc.getElementById("game-menu");
    doc.getElementById("gameMenuBtn").addEventListener("click", () => menu.showModal());
    menu.addEventListener("click", (event) => { if (event.target === menu || event.target.closest("button, a")) menu.close(); });
    doc.getElementById("howBtn").addEventListener("click", openHowTo);
    // Starting over clears the game for both, so it asks first.
    const restart = doc.getElementById("own-restart");
    doc.getElementById("resetBtn").addEventListener("click", () => restart.showModal());
    doc.getElementById("own-restart-no").addEventListener("click", () => restart.close());
    doc.getElementById("own-restart-yes").addEventListener("click", () => { restart.close(); page = {}; act("reset"); });
    room.connect();
  }

  return { screen, draw, refresh, run, sameScreen, writingAhead, lie };
});
