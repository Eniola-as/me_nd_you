// A full-screen picture to post after a game (owner, 2026-12-26): something
// funny or proud about the two of you, with the score as the proof. Drawn on
// this phone and sent nowhere by us. It never holds a name, an answer or a
// question; a drawing only when the person posting drew it. A photo put
// behind it is read here, for the picture, and never leaves the phone.
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else window.story = factory();
})(typeof self !== "undefined" ? self : this, function () {
  const WIDTH = 1080, HEIGHT = 1920;
  const RED = "#de3148", GOLD = "#ffc857", INK = "#1a1113", WHITE = "#fff";

  const times = (n) => ["no", "one", "two", "three", "four", "five"][n] || String(n);
  const ended = (facts) => (facts.me == null ? "team" : facts.me > facts.them ? "won" : facts.me < facts.them ? "lost" : "tie");

  // What each picture can say: [[big, line by line], small]. The person
  // presses for another until one sounds like them.
  const SAYS = {
    wave(f) {
      const proof = f.n >= 7 ? `${f.n} times out of ${f.of}, same answer.` : `${f.of} questions. We matched on ${f.n}.`;
      const big = f.n >= 7 ? [["Basically", "one person"], ["Get out of", "my head"], ["One brain,", "two bodies"]]
        : f.n >= 4 ? [["Half a brain", "each"], ["We dey", "get there"], ["Nearly", "telepathic"]]
          : [["Love is not", "telepathy"], ["Same couple,", "different planets"], ["Network", "dey fluctuate"]];
      return big.map((words) => [words, proof]);
    },
    draw(f) {
      if (!f.strokes) return [[["Modern art"], `${f.n} of ${f.of} guessed. We tried.`], [["Two artists,", "zero training"], `${f.n} of ${f.of} guessed.`]];
      const proof = !f.solved ? "My person still has no idea what this is."
        : f.tries === 1 ? "My person got it in one look." : `Took my person ${times(f.tries)} tries. ${times(f.tries)[0].toUpperCase()}${times(f.tries).slice(1)}.`;
      return [["My finest work"], ["Museum piece"], ["No notes."]].map((words) => [words, proof]);
    },
    ayo(f) {
      const score = `Ayo, ${Math.max(f.me, f.them)} to ${Math.min(f.me, f.them)}.`;
      return { won: [[["Retired them"], `${score} Pray for my person.`], [["Chief of", "the board"], `${score} No rematch requested.`], [["I warned them"], score]],
        lost: [[["We don't talk", "about this"], `${score} The board was tilted.`], [["I let them", "win"], `${score} That's my story.`]],
        tie: [[["Nobody", "blinked"], `${score} We go again.`]] }[ended(f)];
    },
    truths(f) {
      const score = `Lies caught: ${Math.max(f.me, f.them)} to ${Math.min(f.me, f.them)}.`;
      return { won: [[["You can't lie", "to me"], score], [["Human lie", "detector"], score]],
        lost: [[["Fooled by my", "own person"], score], [["I trusted", "too much"], score]],
        tie: [[["Two very", "good liars"], score], [["We both lie", "beautifully"], score]] }[ended(f)];
    },
    who_knows(f) {
      const score = "It's official now. We checked.";
      return { won: [[["I know you", "better."], score], [["Certified", "expert in us"], score]],
        lost: [[["Okay, you", "know me."], "I will be studying for the rematch."], [["They read me", "like a book"], score]],
        tie: [[["We know too", "much"], "Dead even. Nobody is safe."]],
        team: [[["We did our", "homework"], `${f.n} points, together.`], [["Ask us", "anything"], `${f.n} points, together.`]] }[ended(f)];
    },
    emoji(f) {
      return { won: [[["I speak", "fluent emoji"], "My person needs subtitles."]], lost: [[["I need", "subtitles"], "My person speaks fluent emoji."]],
        tie: [[["We both speak", "emoji"], "Dead even."]],
        team: [[["Fluent in", "emoji"], `${f.n} points, together.`], [["Words are", "overrated"], `${f.n} points, together.`]] }[ended(f)];
    },
    truth: () => [[["I did the", "dare."], "No, I'm not telling you what it was."], [["I told", "the truth."], "And we're still together."], [["Never pick", "dare first"], "Learn from me."]],
    challenge: () => [[["We did", "the dare"], "There is no video. Don't ask."], [["Dared.", "Done."], "Your turn."]],
    questions: () => [[["We asked the", "real ones"], "Not the how was your day ones."], [["I learnt", "something today"], "And no, I can't tell you."], [["Talked till", "late again"], "One card at a time."]],
    would: () => [[["We'd rather", "argue"], "Would you rather? We could not agree."], [["Impossible", "choices"], "We made them anyway."]],
    mixed: () => [[["One of", "everything"], "Questions, dares and a little trouble."], [["Date night,", "sorted"], "No reservation needed."]],
    spicy: () => [[["This one", "stays with us"], "Nice try."], [["No further", "questions"], "Thank you."]],
  };

  // The line above the address, on each.
  const ASKS = { wave: "Can you two do better?", draw: "What would you say it is?", ayo: "Think you can beat yours?", truths: "Can you spot the lie?",
    who_knows: "Who knows who best?", emoji: "Can you two decode it?", truth: "Truth or dare?", challenge: "Dare your person" };
  // Ground and ink.
  const LOOKS = { wave: ["#4a2f8f", WHITE], draw: ["#f2c14e", "#1a1400"], ayo: ["#2d4a36", WHITE], truths: ["#1d3f5e", WHITE], who_knows: [WHITE, INK],
    emoji: ["#ff8a4c", INK], truth: ["#143c30", WHITE], challenge: [GOLD, INK], questions: [RED, WHITE], would: ["#1a1113", WHITE], mixed: ["#4a2f8f", WHITE], spicy: ["#3b0b17", WHITE] };

  // The same lines in a friends space, where nobody is a couple.
  const FRIENDS = [[/\bmy person\b/g, "my friend"], [/\bMy person\b/g, "My friend"], [/\byour person\b/g, "your friend"], [/Same couple/, "Same group chat"],
    [/still together/, "still friends"], [/Date night/, "Friday night"], [/\bown person\b/, "own friend"], [/\byours\?$/, "your friends?"]];

  function says(facts) {
    const say = (text) => (facts.friends ? FRIENDS.reduce((now, [from, to]) => now.replace(from, to), text) : text);
    return SAYS[facts.game](facts).map(([big, small]) => ({ big: big.map(say), small: say(small), ask: say(ASKS[facts.game] || "Play it with your person") }));
  }

  // --- Drawing ---

  function box(pen, x, y, w, h, r, fill, { turn = 0, alpha = 1, line = 0 } = {}) {
    pen.save();
    pen.globalAlpha = alpha;
    pen.translate(x + w / 2, y + h / 2);
    pen.rotate((turn * Math.PI) / 180);
    const [a, b] = [-w / 2, -h / 2];
    pen.beginPath();
    pen.moveTo(a + r, b);
    pen.arcTo(-a, b, -a, -b, r);
    pen.arcTo(-a, -b, a, -b, r);
    pen.arcTo(a, -b, a, b, r);
    pen.arcTo(a, b, -a, b, r);
    pen.closePath();
    if (line) {
      pen.strokeStyle = fill;
      pen.lineWidth = line;
      pen.stroke();
    } else {
      pen.fillStyle = fill;
      pen.fill();
    }
    pen.restore();
  }

  function round(pen, x, y, r, fill) {
    pen.fillStyle = fill;
    pen.beginPath();
    pen.arc(x, y, r, 0, 2 * Math.PI);
    pen.fill();
  }

  // Words on their baseline, smaller if they'd run off.
  function words(pen, x, y, size, text, fill, { align = "left", weight = 700, width = WIDTH - 160, turn = 0 } = {}) {
    let px = size;
    do {
      pen.font = `${weight} ${px}px Outfit, sans-serif`;
      px -= 4;
    } while (px > 24 && pen.measureText(text).width > width);
    pen.fillStyle = fill;
    pen.textAlign = align;
    pen.textBaseline = "alphabetic";
    pen.save();
    pen.translate(x, y);
    pen.rotate((turn * Math.PI) / 180);
    pen.fillText(text, 0, 0);
    pen.restore();
  }

  // The big words, every line the same size.
  function headline(pen, lines, top, step, size, fill) {
    pen.font = `700 ${size}px Outfit, sans-serif`;
    const widest = Math.max(...lines.map((text) => pen.measureText(text).width));
    const px = Math.floor(size * Math.min(1, (WIDTH - 160) / widest));
    lines.forEach((text, i) => words(pen, 80, top + i * step, px, text, fill, { width: Infinity }));
  }

  // A card whose words are covered: whatever it said is theirs.
  function covered(pen, bar, stamp, { turn = -7, paper = WHITE } = {}) {
    box(pen, 276, 750, 556, 500, 44, "#000", { turn, alpha: 0.3 });
    box(pen, 262, 730, 556, 500, 44, paper, { turn });
    pen.save();
    pen.translate(540, 980);
    pen.rotate((turn * Math.PI) / 180);
    [436, 360, 408].forEach((w, i) => box(pen, -218, -180 + i * 86, w, 58, 10, bar));
    if (stamp) {
      box(pen, -100, 88, 340, 112, 16, RED, { turn: -9, line: 12 });
      words(pen, 74, 164, 64, stamp, RED, { align: "center", width: 290, turn: -9 });
    }
    pen.restore();
  }

  function podium(pen, left, right, crown) {
    pen.save();
    pen.translate(0, 50);
    box(pen, 150, 1010, 350, 290, 0, "#2b2326");
    box(pen, 560, 800, 370, 500, 0, RED);
    words(pen, 325, 1220, 190, String(left), WHITE, { align: "center", width: 310 });
    words(pen, 745, 1160, 280, String(right), WHITE, { align: "center", width: 330 });
    if (crown) {
      pen.fillStyle = GOLD;
      pen.beginPath();
      [[640, 770], [618, 650], [692, 702], [746, 614], [800, 702], [874, 650], [852, 770]].forEach(([x, y], i) => (i ? pen.lineTo(x, y) : pen.moveTo(x, y)));
      pen.closePath();
      pen.fill();
    }
    pen.restore();
  }

  const ART = {
    wave(pen, f) { // The overlap is the score.
      const high = f.n >= 7;
      const apart = 40 + (1 - f.n / f.of) * 205;
      const [a, b] = high ? ["#ffb3bc", GOLD] : ["#ff8a4c", "#8fdcff"];
      round(pen, 540 - apart, 1090, 250, a);
      round(pen, 540 + apart, 1090, 250, b);
      pen.save();
      pen.beginPath();
      pen.arc(540 - apart, 1090, 250, 0, 2 * Math.PI);
      pen.clip();
      round(pen, 540 + apart, 1090, 250, WHITE);
      pen.restore();
      words(pen, 540, 1135, high ? 150 : 110, String(f.n), high ? "#b81f36" : "#4a2f8f", { align: "center", width: 300 });
    },
    draw(pen, f, { paper }) {
      box(pen, 0, 1290, WIDTH, 630, 0, "#d9a22c");
      const drawing = f.strokes && paper(f.strokes);
      if (!drawing) return covered(pen, "#8a5a1a", "", { turn: 4 });
      pen.strokeStyle = "#6b4a10";
      pen.lineWidth = 8;
      pen.beginPath();
      pen.moveTo(330, 640);
      pen.lineTo(540, 560);
      pen.lineTo(750, 640);
      pen.stroke();
      box(pen, 184, 652, 740, 740, 0, "#6b4a10", { alpha: 0.35 });
      box(pen, 170, 630, 740, 740, 0, "#8a5a1a");
      box(pen, 194, 654, 692, 692, 0, "#e8b64c");
      pen.drawImage(drawing, 226, 686, 628, 628);
      return null;
    },
    ayo(pen, f) {
      pen.save();
      pen.translate(540, 1010);
      pen.rotate((-6 * Math.PI) / 180);
      box(pen, -430, -190, 860, 420, 120, "#4c2912");
      box(pen, -430, -210, 860, 420, 120, "#8f5630");
      const left = [1, 0, 2, 0, 0, 3, 0, 1, 0, 0, 2, 0];
      left.forEach((seeds, i) => {
        const [x, y] = [-335 + (i % 6) * 134, i < 6 ? -90 : 90];
        round(pen, x, y, 56, "#5b3217");
        [[0, 0], [-20, 14], [18, 16]].slice(0, seeds).forEach(([a, b]) => round(pen, x + a, y + b, 17, "#cfcac2"));
      });
      pen.restore();
      words(pen, 300, 1400, 130, String(f.me), GOLD, { align: "center", width: 300 });
      words(pen, 540, 1385, 60, "to", WHITE, { align: "center", weight: 400 });
      words(pen, 780, 1400, 130, String(f.them), WHITE, { align: "center", width: 300 });
    },
    truths(pen, f) {
      [["#fff", 740, -3, 640], ["#fff", 900, 2, 560], [RED, 1070, -5, 680]].forEach(([fill, y, turn, w]) => {
        box(pen, 130, y, 820, 130, 34, fill, { turn });
        box(pen, 180, y + 50, w, 30, 15, fill === RED ? WHITE : "#1d3f5e", { turn, alpha: fill === RED ? 1 : 0.35 });
      });
      box(pen, 610, 1190, 330, 120, 16, GOLD, { turn: -9, line: 12 });
      words(pen, 782, 1268, 72, "THE LIE", GOLD, { align: "center", width: 290, turn: -9 });
      return f;
    },
    who_knows(pen, f) {
      if (f.me == null) {
        round(pen, 540, 1060, 290, GOLD);
        return words(pen, 540, 1140, 230, String(f.n), INK, { align: "center", width: 480 });
      }
      return podium(pen, Math.min(f.me, f.them), Math.max(f.me, f.them), f.me !== f.them);
    },
    emoji(pen) {
      ["\u{1F9E0}", "\u{1F92F}", "\u{1F440}", "\u{1F451}"].forEach((face, i) => {
        const [x, y] = [150 + (i % 2) * 400, 720 + Math.floor(i / 2) * 370];
        box(pen, x, y, 380, 340, 60, i % 3 ? WHITE : INK, { turn: [-4, 3, 4, -3][i] });
        words(pen, x + 190, y + 240, 200, face, INK, { align: "center", weight: 400, width: 400 });
      });
    },
    truth: (pen) => covered(pen, "#143c30", "DONE"),
    challenge(pen) {
      box(pen, 240, 760, 600, 600, 300, WHITE);
      pen.strokeStyle = "#2e9e5b";
      pen.lineWidth = 90;
      pen.lineCap = pen.lineJoin = "round";
      pen.beginPath();
      pen.moveTo(400, 1070);
      pen.lineTo(505, 1180);
      pen.lineTo(690, 950);
      pen.stroke();
    },
    questions(pen) {
      box(pen, 120, 760, 620, 250, 60, "#a81f34", { turn: -3 });
      box(pen, 340, 1080, 620, 250, 60, WHITE, { turn: 3 });
      [[180, 835, 480, "#ffb3bc", -3], [180, 905, 330, "#ffb3bc", -3], [400, 1155, 480, RED, 3], [400, 1225, 300, RED, 3]].forEach(([x, y, w, fill, turn]) => box(pen, x, y, w, 36, 18, fill, { turn }));
    },
    would(pen) {
      box(pen, 80, 760, 450, 600, 50, "#3a2f33");
      box(pen, 550, 760, 450, 600, 50, RED);
      words(pen, 305, 1150, 260, "A", WHITE, { align: "center" });
      words(pen, 775, 1150, 260, "B", WHITE, { align: "center" });
      round(pen, 540, 1060, 90, INK);
      words(pen, 540, 1080, 62, "or", WHITE, { align: "center" });
    },
    mixed(pen) {
      [[-16, "#8fdcff"], [-5, GOLD], [6, "#5cc88c"], [17, RED]].forEach(([turn, fill], i) => box(pen, 210 + i * 80, 780 + Math.abs(i - 1.5) * 24, 420, 560, 44, fill, { turn }));
      words(pen, 690, 1130, 220, "?", WHITE, { align: "center", turn: 17 });
    },
    spicy: (pen) => covered(pen, "#3b0b17", "OURS", { turn: 6 }),
  };

  // The person's photo, filling the picture, with the words on a dark foot.
  function behind(pen, photo) {
    const [w, h] = [photo.naturalWidth || photo.width, photo.naturalHeight || photo.height];
    const scale = Math.max(WIDTH / w, HEIGHT / h);
    pen.drawImage(photo, (WIDTH - w * scale) / 2, (HEIGHT - h * scale) / 2, w * scale, h * scale);
    box(pen, 0, 1160, WIDTH, 760, 0, "#0d0d0d", { alpha: 0.78 });
  }

  function signOff(pen, ink, ask, host) {
    box(pen, 80, 1532, 46, 66, 9, ink, { turn: -11, alpha: 0.45 });
    box(pen, 114, 1532, 46, 66, 9, ink, { turn: 9 });
    words(pen, 196, 1552, 40, ask, ink, { width: 800 });
    words(pen, 196, 1602, 36, host, ink, { weight: 400, width: 800 });
  }

  // `line` is one of says(facts); `tools` is {paper, photo}.
  function paint(pen, facts, line, host, tools = {}) {
    const [ground, ink] = LOOKS[facts.game];
    if (tools.photo) {
      behind(pen, tools.photo);
      const two = line.big.length > 1;
      headline(pen, line.big, two ? 1262 : 1310, 102, two ? 104 : 124, WHITE);
      words(pen, 80, 1440, 48, line.small, WHITE, { weight: 400 });
      return signOff(pen, WHITE, line.ask, host);
    }
    const high = facts.game === "wave" && facts.n >= 7;
    box(pen, 0, 0, WIDTH, HEIGHT, 0, high ? RED : ground);
    if (facts.game === "who_knows") box(pen, 0, 0, WIDTH, 700, 0, RED); // The words on red, the podium on white.
    ART[facts.game](pen, facts, tools);
    const top = facts.game === "who_knows" ? WHITE : ink;
    const two = line.big.length > 1;
    const lower = facts.game === "draw" ? 330 : 390;
    headline(pen, line.big, lower, facts.game === "draw" ? 118 : 140, facts.game === "draw" ? 116 : 136, top);
    words(pen, 80, lower + (two ? (facts.game === "draw" ? 118 : 140) : 0) + 95, 52, line.small, top, { weight: 400 });
    return signOff(pen, ink, line.ask, host);
  }

  // --- What a finished game gives it ---

  // Who Knows Who Best and Emoji Decoder, from a round's or the game's end.
  function fromState(state, game, over) {
    if (!state || !SAYS[game]) return null;
    if (state.style === "team") {
      const n = over ? state.team_total : state.team_score;
      return n ? { game, n } : null;
    }
    const [me, them] = over ? [state.totals && state.totals.mine, state.totals && state.totals.partner] : [state.my_score, state.partner_score];
    return me == null || them == null || me + them === 0 ? null : { game, me, them };
  }

  // Their own drawing that took the most guessing: the funniest one.
  function fromDrawings(results, n, of) {
    const mine = (results || []).filter((r) => r.yours && r.strokes && r.strokes.length)
      .map((r) => ({ strokes: r.strokes, solved: r.solved, tries: r.guesses.length }));
    mine.sort((a, b) => a.solved - b.solved || b.tries - a.tries);
    return { game: "draw", n, of, ...(mine[0] || {}) };
  }

  // --- The sheet: look at it, change it, post it ---

  function open(win, facts) {
    const doc = win.document;
    const lines = says(facts);
    let at = 0;
    let photo = null;
    let ready = null;
    const make = (tag, props, ...inside) => {
      const node = Object.assign(doc.createElement(tag), props);
      node.append(...inside);
      return node;
    };
    const canvas = make("canvas", { width: WIDTH, height: HEIGHT, className: "story-picture" });
    canvas.setAttribute("role", "img");
    const paper = (strokes) => {
      if (!win.sketch) return null;
      const sheet = win.sketch.paper(doc, "", 628);
      win.sketch.show(sheet, strokes);
      return sheet;
    };
    function draw() {
      const line = lines[at];
      canvas.setAttribute("aria-label", `${line.big.join(" ")} ${line.small}`);
      paint(canvas.getContext("2d"), facts, line, win.location.host, { paper, photo });
      // Made now, so that Share can open the phone's sheet straight from the tap.
      const making = ready = new Promise((resolve) => canvas.toBlob(resolve, photo ? "image/jpeg" : "image/png", 0.9)).then((blob) => {
        if (blob && making === ready) making.file = new win.File([blob], photo ? "me-and-you.jpg" : "me-and-you.png", { type: blob.type });
        return making.file;
      });
    }
    const note = make("p", { className: "story-note", textContent: "No names and no answers on it." });
    note.setAttribute("role", "status");
    const another = make("button", { type: "button", id: "story-another", className: "secondary", textContent: "Another line", hidden: lines.length < 2 });
    const pick = make("input", { type: "file", accept: "image/*", id: "story-photo", hidden: true });
    const behindIt = make("button", { type: "button", id: "story-photo-btn", className: "secondary", textContent: "Our photo behind it" });
    const post = make("button", { type: "button", id: "story-post", className: "primary", textContent: "Post it" });
    const close = make("button", { type: "button", id: "story-close", className: "story-close", textContent: "Close" });
    const sheet = make("dialog", { id: "story", className: "story" }, canvas,
      make("div", { className: "story-tools" }, make("div", { className: "story-two" }, another, behindIt), pick, post, note, close));
    sheet.setAttribute("aria-label", "A picture for your story");

    another.addEventListener("click", () => {
      at = (at + 1) % lines.length;
      draw();
    });
    behindIt.addEventListener("click", () => {
      if (!photo) return pick.click();
      photo = null;
      behindIt.textContent = "Our photo behind it";
      return draw();
    });
    pick.addEventListener("change", () => {
      const file = pick.files && pick.files[0];
      pick.value = "";
      if (!file) return;
      const url = win.URL.createObjectURL(file);
      const image = doc.createElement("img");
      image.onload = () => {
        photo = image;
        behindIt.textContent = "Take the photo off";
        note.textContent = "Your photo stays on this phone until you post it.";
        draw();
        win.URL.revokeObjectURL(url);
      };
      image.onerror = () => {
        note.textContent = "We couldn't open that photo. Try another one.";
        win.URL.revokeObjectURL(url);
      };
      image.src = url;
    });
    post.addEventListener("click", async () => {
      const file = ready.file || await ready;
      if (!file) return;
      if (win.navigator.canShare && win.navigator.canShare({ files: [file] })) {
        await win.navigator.share({ files: [file] }).catch(() => {}); // Closed the phone's sheet.
        return;
      }
      const link = doc.createElement("a");
      link.href = win.URL.createObjectURL(file);
      link.download = file.name;
      link.click();
      note.textContent = "Saved. Post it from your photos or downloads.";
      win.setTimeout(() => win.URL.revokeObjectURL(link.href), 10000);
    });
    close.addEventListener("click", () => sheet.close());
    sheet.addEventListener("close", () => sheet.remove());
    doc.body.append(sheet);
    const fonts = doc.fonts && doc.fonts.load ? Promise.all([700, 400].map((w) => doc.fonts.load(`${w} 40px Outfit`))).catch(() => {}) : null;
    draw();
    if (fonts) fonts.then(() => sheet.isConnected && draw());
    sheet.showModal();
    return sheet;
  }

  return { says, paint, fromState, fromDrawings, open, GAMES: Object.keys(SAYS), ART, LOOKS };
});
