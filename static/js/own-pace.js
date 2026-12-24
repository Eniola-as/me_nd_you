// Same Wavelength and Two Truths and a Lie (game/own_pace.html). The server
// (play.games.wavelength, play.games.two_truths) says which screen this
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

  // Same Wavelength.
  function wave(s, partner) {
    const top = { where: "Same Wavelength", score: "" };
    if (s.screen === "choose") {
      return { ...top, title: "Same Wavelength", parts: [
        { p: `Ten prompts. Say what you think ${partner} will say. Every match is a point for the two of you.` },
        { p: "Play together, or answer all ten now and see the matches later." },
      ], buttons: [{ label: "Start", act: ["start"] }] };
    }
    const c = s.current;
    top.score = `Matches so far: ${s.score}`;
    if (s.screen === "answer") {
      return { ...top, where: `Prompt ${c.prompt + 1} of ${s.total}`, title: c.text, form: {
        label: `Your answer. ${partner} sees it once you've both answered.`, max: s.max_chars, button: "Send",
        act: (text) => ["answer", { prompt: c.prompt, text }] } };
    }
    if (s.screen === "reveal") {
      const rows = [{ text: c.my_answer, who: "You", good: c.matched === true }, { text: c.partner_answer, who: partner, good: c.matched === true }];
      const asking = c.verdict === "close" && c.my_vote == null && c.matched !== false;
      const title = c.matched === true ? "Same wavelength!" : asking || c.matched === null ? "So close!" : "Not this time";
      const next = { label: "Next", act: ["next", { prompt: c.prompt }] };
      return { ...top, where: `Prompt ${c.prompt + 1} of ${s.total}`, lead: c.text, title, rows, celebrate: c.matched === true,
        parts: asking ? [{ p: "Count it? You both have to agree." }]
          : c.matched === null ? [{ p: `You said it counts. It scores if ${partner} agrees.` }] : [],
        two: asking ? [{ label: "Count it", act: ["vote", { prompt: c.prompt, count: true }] },
          { label: "Not this one", act: ["vote", { prompt: c.prompt, count: false }], secondary: true }] : null,
        // Voted "no", or the other did: it's settled. A server vote is needed before Next only while it's open.
        buttons: asking ? [] : [c.verdict === "close" && c.my_vote == null
          ? { label: "Next", act: ["vote", { prompt: c.prompt, count: false }] } : next] };
    }
    if (s.screen === "waiting") {
      return { ...top, title: s.waiting_votes ? "Nearly there" : "All ten sent", parts: [
        { p: s.waiting_votes ? `A close one is waiting for ${partner} to say if it counts.`
          : `Now it's ${partner}'s turn. We'll show the matches as they answer.` },
        { p: s.partner_answered && !s.waiting_votes ? `${partner} has answered ${s.partner_answered} of ${s.total}.` : "" }] };
    }
    return { ...top, where: "Same Wavelength", score: "", title: s.score >= 7 ? "One brain, two people" : s.score >= 4 ? "Getting close" : "Plenty to learn yet",
      big: `${s.score} of ${s.total}`, stars: STARS(s.stars || 0), celebrate: true,
      parts: [{ p: s.new_best ? "New best for the two of you!" : "" }, { p: newsLine(s.news) }],
      details: { label: "See every prompt", rows: (s.results || []).map((r) => ({
        text: `${r.text} You said ${r.my_answer}, ${partner} said ${r.partner_answer}.`, who: r.matched ? "✓" : "✗", good: r.matched })) },
      share: { game: "Same Wavelength", score: String(s.score), of: `of ${s.total}`, line: "on the same wavelength" },
      buttons: [{ label: "Play again", act: ["new_game"] }] };
  }

  // Two Truths and a Lie.
  function truths(s, partner, page = {}) {
    const top = { where: `Round ${s.number} of ${s.rounds}`, score: `You ${s.my_score} · ${partner} ${s.partner_score}` };
    const c = s.current;
    const writing = s.screen === "write" || (s.screen === "waiting" && page.writeAhead && s.can_write_ahead);
    if (s.screen === "choose") {
      return { where: "Two Truths and a Lie", score: "", title: "Two Truths and a Lie", parts: [
        { p: `Write three things about yourself: two true, one a lie. ${partner} has to catch the lie. Three rounds.` },
      ], buttons: [{ label: "Start", act: ["start"] }] };
    }
    if (writing) {
      const round = s.screen === "write" ? s.number - 1 : s.write_round;
      return { ...top, where: `Round ${round + 1} of ${s.rounds}`, title: "Three things about you",
        lead: `Two true, one a lie. Tap the one that's a lie: ${partner} sees which only after guessing.`,
        write: { round, max: s.max_chars, button: `Send to ${partner}` } };
    }
    if (s.screen === "guess") {
      return { ...top, title: `Which one is ${partner}'s lie?`,
        picks: c.lines.map((text, i) => ({ text: text || "Hidden", hidden: !text, id: i })),
        pickAct: (pick) => ["guess", { round: c.round, pick }], hideAct: (line) => ["hide", { round: c.round, line }] };
    }
    if (s.screen === "reveal") {
      return { ...top, title: c.caught ? "You caught it!" : `${partner} fooled you`, celebrate: c.caught,
        rows: c.lines.map((text, i) => ({ text: text || "Hidden", who: i === c.lie ? "The lie" : "True", good: i !== c.lie, bad: i === c.lie })),
        parts: [{ p: "Ask about the true ones. That's where the stories are." }],
        buttons: [{ label: "Next", act: ["next", { round: c.round }] }] };
    }
    if (s.screen === "waiting") {
      return { ...top, title: `Over to ${partner}`, parts: [{ p: `We'll tell you when ${partner} has played.` }],
        buttons: s.can_write_ahead ? [{ label: "Write my next three now", page: { writeAhead: true }, secondary: true }] : [] };
    }
    const title = s.winner === "you" ? "You win!" : s.winner === "partner" ? `${partner} wins!` : "It's a tie!";
    return { ...top, where: "Two Truths and a Lie", score: "", title, big: `${s.my_score} : ${s.partner_score}`, celebrate: s.winner !== "partner",
      parts: [{ p: newsLine(s.news) }],
      details: { label: "How your lies did", rows: (s.results || []).map((r) => ({ text: r.lie, who: r.caught ? "Caught" : "Got away", good: !r.caught })) },
      share: { game: "Two Truths and a Lie", score: `${s.my_score} : ${s.partner_score}`, of: "", line: "lies caught" },
      buttons: [{ label: "Play again", act: ["new_game"] }] };
  }

  function screen(game, state, names, page) {
    const partner = (names && names.partner) || "Your partner";
    return (game === "wavelength" ? wave : truths)(state, partner, page);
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

  function draw(doc, view, act, setPage, shareResult) {
    const button = (b) => el(doc, "button", { type: "button", class: b.secondary ? "secondary" : "", textContent: b.label,
      on: ["click", () => (b.page ? setPage(b.page) : act(...b.act))] });
    const row = (r) => el(doc, "div", { class: `own-row${r.good ? " good" : r.bad ? " bad" : ""}` },
      el(doc, "span", { textContent: r.text }), el(doc, "small", { textContent: r.who }));
    const out = [];
    if (view.lead) out.push(el(doc, "p", { class: "own-lead", textContent: view.lead }));
    if (view.title) out.push(el(doc, "h2", { textContent: view.title }));
    if (view.big) out.push(el(doc, "p", { class: "own-big", textContent: view.big }));
    if (view.stars) out.push(el(doc, "p", { class: "own-lead", textContent: view.stars }));
    for (const r of view.rows || []) out.push(row(r));
    for (const part of view.parts || []) if (part.p) out.push(el(doc, "p", { class: "own-lead", textContent: part.p }));
    if (view.form) {
      const input = el(doc, "input", { type: "text", id: "own-answer", maxLength: view.form.max, autocomplete: "off", enterKeyHint: "send", required: true });
      const form = el(doc, "form", {}, el(doc, "label", { htmlFor: "own-answer", textContent: view.form.label }), input,
        el(doc, "button", { type: "submit", textContent: view.form.button }));
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (input.value.trim()) act(...view.form.act(input.value.trim()));
      });
      out.push(form);
      view.focus = input;
    }
    if (view.write) {
      let lie = null;
      const inputs = [0, 1, 2].map((i) => el(doc, "input", { type: "text", maxLength: view.write.max, autocomplete: "off", "aria-label": `Thing ${i + 1}` }));
      const lies = inputs.map((_, i) => el(doc, "button", { type: "button", textContent: "Lie", "aria-pressed": "false", "aria-label": `Thing ${i + 1} is the lie` }));
      const send = el(doc, "button", { type: "button", textContent: view.write.button, disabled: true });
      const check = () => { send.disabled = lie === null || inputs.some((x) => !x.value.trim()); };
      lies.forEach((b, i) => b.addEventListener("click", () => {
        lie = i;
        lies.forEach((other, j) => other.setAttribute("aria-pressed", String(i === j)));
        check();
      }));
      inputs.forEach((x) => x.addEventListener("input", check));
      send.addEventListener("click", () => act("write", { round: view.write.round, lines: inputs.map((x) => x.value.trim()), lie }));
      out.push(...inputs.map((x, i) => el(doc, "div", { class: "own-line" }, x, lies[i])), send);
    }
    if (view.picks) {
      let pick = null;
      const lock = el(doc, "button", { type: "button", textContent: "Lock it in", disabled: true, on: ["click", () => act(...view.pickAct(pick))] });
      const options = view.picks.map((p) => el(doc, "button", { type: "button", class: "own-pick", textContent: p.text, "aria-pressed": "false",
        on: ["click", () => {
          pick = p.id;
          options.forEach((o, i) => o.setAttribute("aria-pressed", String(view.picks[i].id === pick)));
          lock.disabled = false;
        }] }));
      const hide = el(doc, "details", {}, el(doc, "summary", { class: "help-text", textContent: "Hide one of these" }),
        ...view.picks.filter((p) => !p.hidden).map((p) => el(doc, "button", { type: "button", class: "own-pick", textContent: `Hide: ${p.text}`,
          on: ["click", () => act(...view.hideAct(p.id))] })));
      out.push(...options, lock, hide);
    }
    if (view.details && view.details.rows.length) {
      out.push(el(doc, "details", {}, el(doc, "summary", { textContent: view.details.label }), ...view.details.rows.map(row)));
    }
    const actions = el(doc, "div", { class: "own-actions" });
    if (view.two) actions.append(el(doc, "div", { class: "own-two" }, ...view.two.map(button)));
    actions.append(...(view.buttons || []).map(button));
    if (view.share && shareResult) actions.append(el(doc, "button", { type: "button", class: "secondary", textContent: "Share this result", on: ["click", () => shareResult(view.share)] }));
    out.push(actions);
    return out;
  }

  function run(doc, win) {
    const box = doc.getElementById("own-screen");
    if (!box) return;
    const game = box.dataset.game;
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
      sent = { id: room.act(action, payload), action, payload, at, tries, stale: false };
    };
    const again = () => {
      if (sent.tries < 3) act(sent.action, sent.payload, sent.tries + 1);
    };
    function show() {
      const view = screen(game, message.state, message.names, page);
      doc.getElementById("own-where").textContent = view.where;
      doc.getElementById("own-score").textContent = view.score;
      const here = JSON.stringify([message.state.screen, message.state.current, message.state.number, page, message.state.can_write_ahead]);
      if (here === shown) return; // Nothing changed for this player: keep what's being typed.
      const first = shown === null;
      shown = here;
      box.replaceChildren(...draw(doc, view, act, (next) => { page = next; show(); }, win.resultCard && win.resultCard.share));
      if (view.focus && !first) view.focus.focus({ preventScroll: true });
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
        if (next.state.screen !== "waiting") page = {};
        show();
        if (sent && sent.stale) again();
      },
      onDrop: () => line("Reconnecting…", false),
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
    const howto = doc.getElementById("own-howto");
    doc.getElementById("own-help").addEventListener("click", () => howto.showModal());
    doc.getElementById("own-howto-ok").addEventListener("click", () => howto.close());
    room.connect();
  }

  return { screen, draw, run };
});
