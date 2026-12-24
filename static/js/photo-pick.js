// The photo on a win or a thank-you (game/_photo_pick.html). The picture is
// drawn again, smaller, on this device before anything is sent: it goes
// quickly on a weak connection, and where and when it was taken stay behind.
// The server checks it all again (play.photos).
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    const api = factory();
    document.querySelectorAll(".photo-pick").forEach((box) => api.run(box, window));
  }
})(typeof self !== "undefined" ? self : this, function () {
  const SIDE = 1280;
  // Tried in order until one is small enough: [longest side, quality].
  const STEPS = [[SIDE, 0.8], [SIDE, 0.65], [1024, 0.65], [800, 0.6], [640, 0.5]];

  function fit(width, height, side) {
    const scale = Math.min(1, side / Math.max(width, height));
    return [Math.max(1, Math.round(width * scale)), Math.max(1, Math.round(height * scale))];
  }

  async function shrink(picture, max, toBlob) {
    for (const [side, quality] of STEPS) {
      const blob = await toBlob(picture, fit(picture.naturalWidth, picture.naturalHeight, side), quality);
      if (blob && blob.type === "image/jpeg" && blob.size <= max) return blob;
    }
    return null;
  }

  function canvasBlob(doc) {
    return (picture, [width, height], quality) => new Promise((resolve) => {
      const canvas = doc.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      const pen = canvas.getContext("2d");
      pen.fillStyle = "#fff"; // Behind a see-through picture.
      pen.fillRect(0, 0, width, height);
      pen.drawImage(picture, 0, 0, width, height);
      canvas.toBlob(resolve, "image/jpeg", quality);
    });
  }

  function open(doc, url) {
    return new Promise((resolve, reject) => {
      const picture = doc.createElement("img");
      picture.onload = () => resolve(picture);
      picture.onerror = reject;
      picture.src = url;
    });
  }

  function run(box, win) {
    const doc = win.document;
    const [input, label, shown, line, remove] = [
      box.querySelector("input"), box.querySelector("label"), box.querySelector("img"), box.querySelector("p"), box.querySelector("button")];
    const send = box.closest("form").querySelector("button[type=submit]");
    let turn = 0; // Only the newest pick counts, however long an older one takes.
    const show = (url, text) => {
      if (shown.src) win.URL.revokeObjectURL(shown.src);
      if (url) shown.src = url;
      else shown.removeAttribute("src");
      shown.hidden = remove.hidden = !url;
      label.textContent = url ? "Choose another photo" : "Add a photo";
      line.textContent = text;
    };
    const clear = (text = "") => { turn += 1; input.value = ""; send.disabled = false; show(null, text); };
    input.addEventListener("change", async () => {
      const file = input.files[0];
      if (!file) return clear();
      const mine = ++turn;
      send.disabled = true;
      line.textContent = "Getting your photo ready…";
      const from = win.URL.createObjectURL(file);
      let small = null;
      try {
        small = await shrink(await open(doc, from), Number(box.dataset.max), canvasBlob(doc));
      } catch (err) {
        small = null;
      }
      win.URL.revokeObjectURL(from);
      if (mine !== turn) return undefined;
      if (!small) return clear("That photo couldn't be opened here. Try another one.");
      const files = new win.DataTransfer();
      files.items.add(new win.File([small], "photo.jpg", { type: "image/jpeg" }));
      input.files = files.files;
      send.disabled = false;
      show(win.URL.createObjectURL(small), "Only the two of you can see it. Where it was taken is removed.");
      return undefined;
    });
    remove.addEventListener("click", () => { clear(); label.focus(); });
    try {
      new win.DataTransfer(); // An old browser can't swap in the small one, so it isn't offered.
      box.hidden = false;
    } catch (err) {
      box.hidden = true;
    }
  }

  return { fit, shrink, run, STEPS };
});
