// Emoji Decoder keeps the device's own emoji (owner, 2026-11-29): Apple's on
// iPhone, iPad and Mac, always; Android's and Samsung's too. Only a device
// that can't draw emoji properly gets Google's Noto images, served by the app
// (static/emoji/noto/). The test is drawing, not the user agent: the Nigeria
// flag is drawn on a hidden canvas, and if it comes out the same as its two
// letters (as on Windows), images are used. Devices that pass never load one.
// Words stay text; each emoji becomes one image named like game/emoji.py's
// image_keys: its code points in hex joined by "-", variation marks dropped.
// If an image can't load, the device's own emoji shows instead; screen
// readers read each image's alt, the emoji itself.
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
      img.loading = "lazy";
      img.decoding = "async";
      img.onerror = () => img.replaceWith(doc.createTextNode(p.text));
      return img;
    }));
  }

  // iPhone, iPad (also when it asks for the desktop site) and Mac.
  function isApple(nav) {
    const ua = nav.userAgent || "";
    const platform = (nav.userAgentData && nav.userAgentData.platform) || nav.platform || "";
    return /iPhone|iPad|iPod|Macintosh|Mac OS X/.test(ua) || /^(Mac|iP|macOS|iOS)/.test(platform);
  }

  // True when the device draws the flag as a flag. If the check can't run,
  // assume it can: native emoji stay the default.
  function drawsFlags(doc) {
    try {
      const canvas = doc.createElement("canvas");
      canvas.width = 64;
      canvas.height = 40;
      const ctx = canvas.getContext && canvas.getContext("2d", { willReadFrequently: true });
      if (!ctx) return true;
      ctx.textBaseline = "top";
      ctx.font = "32px sans-serif";
      const pixels = (text) => {
        ctx.clearRect(0, 0, 64, 40);
        ctx.fillText(text, 0, 0);
        return Array.from(ctx.getImageData(0, 0, 64, 40).data);
      };
      const flag = pixels("🇳🇬");
      const letters = pixels("🇳​🇬"); // The same two letters, kept apart.
      return flag.length !== letters.length || flag.some((v, i) => v !== letters[i]);
    } catch (e) {
      return true;
    }
  }

  function needsImages(env) {
    if (isApple(env.navigator || {})) return false; // Apple's own emoji, always.
    return !drawsFlags(env.document);
  }

  // Worked out once per page, on the first emoji drawn.
  let decided = null;
  function needsImagesHere() {
    if (decided === null) decided = needsImages({ navigator: self.navigator, document: self.document });
    return decided;
  }

  // Fills el with the text: the device's own emoji, or images where needed.
  function draw(el, text, base, env) {
    const images = env ? needsImages(env) : needsImagesHere();
    if (images) render(el, text, base, env && env.document);
    else el.textContent = text;
  }

  return { parts, keyOf, render, needsImages, draw };
});
