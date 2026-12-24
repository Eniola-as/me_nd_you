// Same Wavelength, Two Truths and a Lie, and Ayo (game/own_pace.html). The
// server (play.games.wavelength, two_truths and ayo) says which screen this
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
    const lastGame = s.last_game ? [{ p: "From your last game, before the new one." }] : [];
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
        { p: s.partner_answered && !s.waiting_votes ? `${partner} has answered ${s.partner_answered} of ${s.total}.` : "" }],
        buttons: s.open_vote != null ? [{ label: "Don't count it, and finish", secondary: true,
          act: ["vote", { prompt: s.open_vote, count: false }] }] : [] };
    }
    return { ...top, where: "Same Wavelength", score: "", title: s.score >= 7 ? "One brain, two people" : s.score >= 4 ? "Getting close" : "Plenty to learn yet",
      big: `${s.score} of ${s.total}`, stars: STARS(s.stars || 0), celebrate: s.score >= 4,
      parts: [{ p: s.new_best ? "New best for the two of you!" : "" }, { p: newsLine(s.news) }],
      details: { label: "See every prompt", rows: (s.results || []).map((r) => ({
        text: `${r.text} You said ${r.my_answer}, ${partner} said ${r.partner_answer}.`, who: r.matched ? "✓" : "✗", good: r.matched })) },
      share: { game: "Same Wavelength", score: String(s.score), of: `of ${s.total}`, line: "on the same wavelength" },
      buttons: [{ label: "Play again", act: ["new_game"] }] };
  }

  // Two Truths and a Lie. `page` is {writeAhead, round} while this player is
  // writing a later round's three, until the server has them.
  const writingAhead = (s, page) => Boolean(page.writeAhead) && s.phase === "playing" && s.written === page.round;
  function truths(s, partner, page = {}) {
    const top = { where: `Round ${s.number} of ${s.rounds}`, score: `You ${s.my_score} · ${partner} ${s.partner_score}` };
    const c = s.current;
    const writing = s.screen === "write" || writingAhead(s, page);
    if (s.screen === "choose") {
      return { where: "Two Truths and a Lie", score: "", title: "Two Truths and a Lie", parts: [
        { p: `Write three things about yourself: two true, one a lie. ${partner} has to catch the lie. Three rounds.` },
      ], buttons: [{ label: "Start", act: ["start"] }] };
    }
    if (writing) {
      const round = s.written;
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
        parts: [{ p: s.last_game ? "From your last game, before the new one." : "" },
          { p: "Ask about the true ones. That's where the stories are." }],
        buttons: [{ label: "Next", act: ["next", { round: c.round }] }] };
    }
    if (s.screen === "waiting") {
      return { ...top, title: `Over to ${partner}`, nudge: true, parts: [{ p: "Your game is safe here until then." }],
        buttons: s.can_write_ahead ? [{ label: "Write my next three now", page: { writeAhead: true, round: s.written }, secondary: true }] : [] };
    }
    const title = s.winner === "you" ? "You win!" : s.winner === "partner" ? `${partner} wins!` : "It's a tie!";
    return { ...top, where: "Two Truths and a Lie", score: "", title, big: `${s.my_score} : ${s.partner_score}`, celebrate: s.winner !== "partner",
      parts: [{ p: newsLine(s.news) }],
      details: { label: "How your lies did", rows: (s.results || []).map((r) => ({ text: r.lie, who: r.caught ? "Caught" : "Got away", good: !r.caught })) },
      share: { game: "Two Truths and a Lie", score: `${s.my_score} : ${s.partner_score}`, of: "", line: "lies caught" },
      buttons: [{ label: "Play again", act: ["new_game"] }] };
  }

  // Ayo: 0 to 5 are this player's pits, left to right; 6 to 11 the other's.
  const seeds = (n) => `${n} seed${n === 1 ? "" : "s"}`;
  function ayo(s, partner) {
    const top = { where: "Ayo", score: `You ${s.my_score} · ${partner} ${s.partner_score}` };
    if (s.screen === "choose") {
      return { ...top, score: "", title: "Ayo", parts: [
        { p: "The old seed game. Sow your seeds round the board, and win the ones that land right." },
        { p: "Most seeds wins. Make a move whenever you like: it waits for you." },
      ], buttons: [{ label: "Start", act: ["start"] }] };
    }
    const last = s.last;
    const said = !last ? "" : last.by_you
      ? `You sowed ${seeds(last.path.length)}${last.gain ? ` and won ${last.gain}` : ""}.`
      : `${partner} sowed ${seeds(last.path.length)}${last.gain ? ` and won ${last.gain} of yours` : ""}.`;
    const board = { pits: s.pits, playable: s.playable, last, partner, act: (pit) => ["sow", { pit }] };
    if (s.screen === "end") {
      const title = s.winner === "you" ? "You win!" : s.winner === "partner" ? `${partner} wins!` : "It's a tie!";
      return { ...top, score: "", title, big: `${s.my_score} : ${s.partner_score}`, celebrate: s.winner !== "partner",
        board: last ? board : null, parts: [{ p: said }, { p: newsLine(s.news) }],
        share: { game: "Ayo", score: `${s.my_score} : ${s.partner_score}`, of: "", line: "seeds won" },
        buttons: [s.last_game ? { label: "On to the new game", act: ["next"] } : { label: "Play again", act: ["new_game"] }] };
    }
    return { ...top, title: s.screen === "play" ? "Your move" : `${partner}'s move`, board, celebrate: false,
      nudge: s.screen !== "play",
      parts: [{ p: said }, { p: s.screen === "play" ? "Tap one of your pits to sow it." : "Your game is safe here until then." }],
      buttons: [{ label: "Give up this game", act: ["give_up"], secondary: true, ask: `${partner} wins this one if you give up.` }] };
  }

  const GAMES = { wavelength: wave, two_truths: truths, ayo };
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

  function draw(doc, view, act, setPage, shareResult, askFirst) {
    const button = (b) => el(doc, "button", { type: "button", class: b.secondary ? "secondary" : "", textContent: b.label,
      on: ["click", () => (b.page ? setPage(b.page) : b.ask ? askFirst(b) : act(...b.act))] });
    const row = (r) => el(doc, "div", { class: `own-row${r.good ? " good" : r.bad ? " bad" : ""}` },
      el(doc, "span", { textContent: r.text }), el(doc, "small", { textContent: r.who }));
    const out = [];
    if (view.lead) out.push(el(doc, "p", { class: "own-lead", textContent: view.lead }));
    // Focused when the screen changes, so a keyboard or screen reader follows.
    if (view.title) out.push(view.heading = el(doc, "h2", { textContent: view.title, tabIndex: -1 }));
    if (view.big) out.push(el(doc, "p", { class: "own-big", textContent: view.big }));
    if (view.stars) out.push(el(doc, "p", { class: "own-lead", textContent: view.stars }));
    if (view.board) {
      const { pits, playable, last, partner, act: sow } = view.board;
      const pit = (i) => {
        const mine = i < 6;
        const step = last ? last.path.lastIndexOf(i) : -1;
        const mark = `${last && last.taken.includes(i) ? " won" : ""}${step >= 0 ? " sown" : ""}`;
        const node = el(doc, mine ? "button" : "div", { class: `ayo-pit${mark}`, ...(mine
          ? { type: "button", disabled: !playable.includes(i), on: ["click", () => act(...sow(i))] } : { role: "img" }),
          "aria-label": `${mine ? "Your" : `${partner}'s`} pit ${mine ? i + 1 : i - 5}: ${seeds(pits[i])}` });
        node.append(el(doc, "span", { class: "ayo-seeds", "aria-hidden": "true" }, ...Array.from({ length: Math.min(pits[i], 12) }, () => el(doc, "i"))),
          el(doc, "b", { textContent: String(pits[i]), "aria-hidden": "true" }));
        if (step >= 0) node.style.setProperty("--step", String(Math.min(step, 24)));
        return node;
      };
      out.push(el(doc, "div", { class: "ayo-board", role: "group", "aria-label": "The board" },
        el(doc, "small", { textContent: partner }),
        el(doc, "div", { class: "ayo-row" }, ...[11, 10, 9, 8, 7, 6].map(pit)),
        el(doc, "div", { class: "ayo-row mine" }, ...[0, 1, 2, 3, 4, 5].map(pit)),
        el(doc, "small", { textContent: "You" })));
    }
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
      const inputs = [0, 1, 2].map((i) => el(doc, "input", { type: "text", maxLength: view.write.max, autocomplete: "off",
        placeholder: ["Something true", "Something else true", "And a lie, in any order"][i], "aria-label": `Thing ${i + 1}` }));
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

  // What decides whether the screen is drawn again. A form being written on
  // stays as it is when the other plays: what's typed is never lost.
  function sameScreen(s, page) {
    if (writingAhead(s, page)) return `writing ${page.round}`;
    return JSON.stringify([s.screen, s.current, s.number, page, s.last_game, s.pits, s.playable, s.open_vote, s.written,
      s.screen === "waiting" ? s.partner_answered : null]);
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
      if (action === "answer" || action === "write") { drafts[draftKey] = null; boxes().forEach((input) => { input.dataset.sent = "1"; }); }
      sent = { id: room.act(action, payload), action, payload, at, tries, stale: false };
    };
    // What's being typed comes back when its question does: a reveal that
    // arrives in the middle never costs anyone their words.
    const drafts = {};
    let draftKey = null;
    const boxes = () => [...box.querySelectorAll("input[type=text]")];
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
      answerYes = () => act(...b.act);
      question.showModal();
    }
    doc.getElementById("own-ask-no").addEventListener("click", () => question.close());
    doc.getElementById("own-ask-yes").addEventListener("click", () => { question.close(); answerYes(); });
    const again = () => {
      if (sent.tries < 3) act(sent.action, sent.payload, sent.tries + 1);
    };
    function show() {
      const view = screen(game, message.state, message.names, page);
      doc.getElementById("own-where").textContent = view.where;
      doc.getElementById("own-score").textContent = view.score;
      const here = sameScreen(message.state, page);
      if (here === shown) return; // Nothing changed for this player: keep what's being typed.
      const first = shown === null;
      keepDrafts();
      shown = here;
      draftKey = `${message.state.number}:${view.form ? message.state.current.prompt : view.write ? view.write.round : ""}`;
      box.replaceChildren(...draw(doc, view, act, (next) => { page = next; show(); }, win.resultCard && win.resultCard.share, askFirst));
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
    // Starting over clears the game for both, so it asks first.
    const restart = doc.getElementById("own-restart");
    doc.getElementById("own-restart-open").addEventListener("click", () => restart.showModal());
    doc.getElementById("own-restart-no").addEventListener("click", () => restart.close());
    doc.getElementById("own-restart-yes").addEventListener("click", () => { restart.close(); page = {}; act("reset"); });
    room.connect();
  }

  return { screen, draw, run };
});
