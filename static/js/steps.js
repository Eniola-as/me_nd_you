// One thing at a time (owner, 2026-12-24): a form or page whose [data-step]
// parts show one by one. Three quick picks (couples/_three.html), sign up in
// two parts, and the welcome after it. Without this script every part shows
// and the form still works.
//
// [data-tap]    a tap on an answer goes on by itself (keyboards get a button)
// [data-count]  counted in the bars at the top
// [data-next]   a button that goes on, once this part is filled in
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    const api = factory();
    for (const block of document.querySelectorAll("[data-steps]")) api.wire(block, document);
  }
})(typeof self !== "undefined" ? self : this, function () {
  const PAUSE = 320; // Long enough to see what you tapped.

  // The part to open on: the first with an error the server sent back.
  function first(steps) {
    const wrong = steps.findIndex((step) => step.querySelector(".error-text, .errors"));
    return wrong === -1 ? 0 : wrong;
  }

  function filled(step) {
    for (const field of step.querySelectorAll("input, select, textarea")) {
      if (!field.checkValidity()) {
        field.reportValidity();
        return false;
      }
    }
    return true;
  }

  function wire(block, doc, later) {
    later = later || setTimeout;
    const steps = [...block.querySelectorAll("[data-step]")];
    if (steps.length < 2) return null;
    const counted = steps.filter((step) => "count" in step.dataset);
    let at = first(steps);
    let moving = false;

    const bars = doc.createElement("div");
    bars.className = "bars";
    for (let i = 0; i < counted.length; i += 1) bars.append(doc.createElement("i"));
    const said = doc.createElement("span");
    bars.append(said);
    steps[0].before(bars);

    const back = doc.createElement("button");
    back.type = "button";
    back.className = "back";
    back.textContent = "Back";
    const onward = doc.createElement("button");
    onward.type = "button";
    onward.textContent = "Next";
    steps[steps.length - 1].after(onward, back);

    const isLast = () => at === steps.length - 1;

    function show(n, focus) {
      at = n;
      moving = false;
      steps.forEach((step, i) => { step.hidden = i !== at; });
      const place = counted.indexOf(steps[at]);
      bars.hidden = place === -1 || counted.length < 2;
      [...bars.querySelectorAll("i")].forEach((bar, i) => bar.classList.toggle("on", i <= place));
      said.textContent = `${place + 1} of ${counted.length}`;
      back.hidden = at === 0 || "nobacks" in block.dataset;
      // An answered part you came back to: a tap goes on, and so does this.
      onward.textContent = isLast() ? "Done" : "Next";
      onward.hidden = !("tap" in steps[at].dataset && steps[at].querySelector("input:checked"));
      const end = block.querySelector("[data-end]");
      if (end) end.hidden = !isLast() || "tap" in steps[at].dataset;
      if (!focus) return;
      const title = steps[at].querySelector(".step-title");
      if (title) title.focus({ preventScroll: true });
      if (block.scrollIntoView && block.getBoundingClientRect().top < 0) block.scrollIntoView();
    }

    function finish() {
      const form = block.closest("form");
      if (form && form.requestSubmit) form.requestSubmit();
      else if (form) form.submit();
    }

    function go() {
      if (moving || !filled(steps[at])) return;
      if (!isLast()) show(at + 1, true);
      else if ("tap" in steps[at].dataset) finish();
    }

    block.addEventListener("click", (event) => {
      if (event.target.closest("[data-next]")) return go();
      const label = event.target.closest("label");
      // The browser clicks the answer itself right after its label: a click
      // that starts on the answer came from a keyboard, which only moves
      // between them, so it gets a button instead.
      if (!label || !steps[at].contains(label) || !("tap" in steps[at].dataset)) return undefined;
      if (event.target.matches("input")) return undefined;
      if (moving) return event.preventDefault();
      moving = true;
      later(() => { moving = false; go(); }, PAUSE);
      return undefined;
    });
    block.addEventListener("change", () => {
      if ("tap" in steps[at].dataset && !moving) {
        onward.textContent = isLast() ? "Done" : "Next";
        onward.hidden = false;
      }
    });
    block.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || !event.target.matches("input") || (isLast() && !("tap" in steps[at].dataset))) return;
      event.preventDefault();
      go();
    });
    onward.addEventListener("click", go);
    back.addEventListener("click", () => show(at - 1, true));
    for (const extra of block.querySelectorAll("[data-with-script]")) extra.hidden = false;
    block.classList.add("steps-on");
    show(at, false);
    return { go, show, at: () => at };
  }

  return { first, wire, PAUSE };
});
