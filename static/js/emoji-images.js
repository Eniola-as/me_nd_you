// Emoji Decoder draws its emoji with Google's Noto images (owner,
// 2026-11-29), served by the app (static/emoji/noto/), so every phone shows
// the same pictures. Words stay text; each emoji becomes one image named
// like game/emoji.py's image_keys: its code points in hex joined by "-",
// variation marks dropped. If an image can't load, the phone's own emoji
// shows instead; screen readers read each image's alt, the emoji itself.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.emojiImages = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const VARIATION = 0xfe0f, KEYCAP = 0x20e3, JOINER = 0x200d;
  const KEYCAP_BASES = new Set([..."0123456789#*"].map((c) => c.codePointAt(0)));
  // The older emoji below U+1F000; everything else there ("½", "·", "–") is text.
  const OLD_EMOJI_SINGLES = new Set([0xa9, 0xae, 0x203c, 0x2049, 0x2122, 0x2139, 0x3030, 0x303d, 0x3297, 0x3299]);
  const regional = (p) => p >= 0x1f1e6 && p < 0x1f200; // Two of these make a flag.
  const skinTone = (p) => p >= 0x1f3fb && p < 0x1f400;

  function startsEmoji(points, i) {
    const p = points[i];
    if (KEYCAP_BASES.has(p)) {
      return points[i + 1] === KEYCAP || (points[i + 1] === VARIATION && points[i + 2] === KEYCAP);
    }
    return (p >= 0x1f000 && !skinTone(p)) || (p >= 0x2194 && p < 0x2c00) || OLD_EMOJI_SINGLES.has(p);
  }

  // [{text}] for words and [{key, text}] for each emoji, in order.
  function parts(text) {
    const points = Array.from(text || "", (c) => c.codePointAt(0));
    const out = [];
    let plain = "";
    let i = 0;
    while (i < points.length) {
      if (!startsEmoji(points, i)) {
        plain += String.fromCodePoint(points[i]);
        i += 1;
        continue;
      }
      const emoji = [points[i]];
      i += 1;
      if (regional(emoji[0]) && i < points.length && regional(points[i])) emoji.push(points[i++]);
      while (i < points.length) {
        if (points[i] === VARIATION || points[i] === KEYCAP || skinTone(points[i])) {
          emoji.push(points[i++]);
        } else if (points[i] === JOINER && i + 1 < points.length) {
          emoji.push(points[i], points[i + 1]);
          i += 2;
        } else {
          break;
        }
      }
      if (plain) out.push({ text: plain });
      plain = "";
      out.push({
        key: emoji.filter((p) => p !== VARIATION).map((p) => p.toString(16)).join("-"),
        text: String.fromCodePoint(...emoji),
      });
    }
    if (plain) out.push({ text: plain });
    return out;
  }

  function keyOf(emoji) {
    const found = parts(emoji).find((p) => p.key);
    return found ? found.key : null;
  }

  // Fills el with the text, each emoji drawn as its image from base.
  function render(el, text, base, doc) {
    doc = doc || document;
    el.replaceChildren(...parts(text).map((p) => {
      if (!p.key) return doc.createTextNode(p.text);
      const img = doc.createElement("img");
      img.src = `${base}${p.key}.svg`;
      img.alt = p.text; // Read as the emoji, as the character would be.
      img.className = "emoji-img";
      img.onerror = () => img.replaceWith(doc.createTextNode(p.text));
      return img;
    }));
  }

  return { parts, keyOf, render };
});
