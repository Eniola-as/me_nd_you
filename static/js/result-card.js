// A picture of a game's result to share (docs/EXPANSION_PLAN.md §5.6), drawn
// on this phone and sent nowhere by us. It holds the game, the score and the
// space's title for it: never a name, an answer or a question.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    window.resultCard = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const PLUM = "#25213D", IVORY = "#FFF7EC", CORAL = "#FF6B5E", YELLOW = "#FFC857", LAVENDER = "#B9A7E8";
  const WIDTH = 1080, HEIGHT = 1350;

  // What a Race / Team up game's end puts on the card; null when there's no
  // score worth a picture.
  function fromState(state, game, gameEnd, shelf) {
    if (!state || !game) return null;
    const team = state.style === "team";
    const title = (state.news && state.news.title) || (shelf && shelf.title) || "";
    if (team) {
      const score = gameEnd ? state.team_total : state.team_score;
      if (!score) return null;
      return { game, score: String(score), of: "points, together", line: title };
    }
    const mine = gameEnd ? state.totals && state.totals.mine : state.my_score;
    const theirs = gameEnd ? state.totals && state.totals.partner : state.partner_score;
    if (mine == null || theirs == null || mine + theirs === 0) return null;
    return { game, score: `${mine} : ${theirs}`, of: gameEnd ? "final score" : "this round", line: title };
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  // The two leaning cards of the logo, simply drawn.
  function twoCards(ctx, x, y) {
    for (const [turn, colour, dx] of [[-0.2, LAVENDER, -58], [0.2, IVORY, 58]]) {
      ctx.save();
      ctx.translate(x + dx, y);
      ctx.rotate(turn);
      ctx.fillStyle = colour;
      roundRect(ctx, -70, -100, 140, 200, 22);
      ctx.fill();
      ctx.restore();
    }
    ctx.save();
    ctx.translate(x + 58, y - 6);
    ctx.rotate(0.2);
    ctx.fillStyle = CORAL;
    ctx.beginPath();
    ctx.moveTo(0, 34);
    ctx.bezierCurveTo(-58, -8, -34, -50, 0, -20);
    ctx.bezierCurveTo(34, -50, 58, -8, 0, 34);
    ctx.fill();
    ctx.restore();
  }

  // The largest size (from `size` down) at which the text fits the width.
  function fit(ctx, text, size, width, weight = 600) {
    let px = size;
    do {
      ctx.font = `${weight} ${px}px Outfit, sans-serif`;
      px -= 4;
    } while (px > 24 && ctx.measureText(text).width > width);
  }

  function paint(ctx, card, host) {
    ctx.fillStyle = PLUM;
    ctx.fillRect(0, 0, WIDTH, HEIGHT);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    twoCards(ctx, WIDTH / 2, 230);
    ctx.fillStyle = LAVENDER;
    fit(ctx, card.game, 60, WIDTH - 160);
    ctx.fillText(card.game, WIDTH / 2, 450);
    ctx.fillStyle = IVORY;
    fit(ctx, card.score, 320, WIDTH - 160);
    ctx.fillText(card.score, WIDTH / 2, 690);
    if (card.of) {
      ctx.fillStyle = IVORY;
      fit(ctx, card.of, 52, WIDTH - 160, 400);
      ctx.fillText(card.of, WIDTH / 2, 890);
    }
    if (card.line) {
      fit(ctx, card.line, 56, WIDTH - 280);
      const width = ctx.measureText(card.line).width + 96;
      ctx.fillStyle = YELLOW;
      roundRect(ctx, (WIDTH - width) / 2, 980, width, 110, 55);
      ctx.fill();
      ctx.fillStyle = PLUM;
      ctx.fillText(card.line, WIDTH / 2, 1037);
    }
    ctx.fillStyle = CORAL;
    fit(ctx, "Can you two beat it?", 48, WIDTH - 160);
    ctx.fillText("Can you two beat it?", WIDTH / 2, 1190);
    ctx.fillStyle = IVORY;
    ctx.font = "400 36px Outfit, sans-serif";
    ctx.fillText(host, WIDTH / 2, 1262);
  }

  async function picture(card) {
    if (document.fonts && document.fonts.ready) await document.fonts.ready;
    const canvas = document.createElement("canvas");
    canvas.width = WIDTH;
    canvas.height = HEIGHT;
    paint(canvas.getContext("2d"), card, location.host);
    return new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
  }

  // The phone's share sheet where it takes pictures; otherwise saved.
  async function share(card) {
    const blob = await picture(card);
    if (!blob) return;
    const file = new File([blob], "me-and-you.png", { type: "image/png" });
    if (navigator.canShare && navigator.canShare({ files: [file] })) {
      try {
        await navigator.share({ files: [file], text: `${card.game} on Me & You: ${location.origin}` });
      } catch (e) {
        // Closed the share sheet.
      }
      return;
    }
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "me-and-you.png";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  }

  return { fromState, share, paint };
});
