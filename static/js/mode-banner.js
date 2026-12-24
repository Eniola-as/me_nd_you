// The couple's shared game mode on member pages (game/_mode_banner.html).
// Notices arrive over the chat connection as "couple-mode" events; the
// banner then reloads the state from the server, which is the authority.
// Switching is a request the partner accepts: nothing here changes the
// game being played until the server says the mode has changed.
(function () {
  const LABELS = {
    questions: "Questions", truth: "Truth or Dare", challenge: "Challenge",
    spicy: "Spicy Only", mixed: "Mixed Mode", would: "Would You Rather", emoji: "Emoji Decoder",
    who_knows: "Who Knows Who Best",
  };
  // Open beside the current game, with no switch to accept (play.modes.OWN_PACE).
  const OWN_PACE = ["wave", "draw", "truths", "ayo"];
  // The couple's comfort level (play.comfort): the lower of the two settings.
  const LEVEL_LABELS = { sweet: "Sweet", spicy: "Spicy" };
  const LOCKED_MESSAGE = "Spicy Only opens once you both pick Spicy.";
  const banner = document.getElementById("mode-banner");
  const stateScript = document.getElementById("mode-state");
  let state = stateScript ? JSON.parse(stateScript.textContent) : { mode: null, version: 0, pending: null };
  const partner = banner ? banner.dataset.partner : "Your partner";
  // This space's pages and API (/s/<id>/, /api/s/<id>/): never another space's.
  const where = document.getElementById("mode-space");
  const SPACE_URL = where ? where.dataset.spaceUrl : "/";
  const SPACE_API = where ? where.dataset.spaceApi : "/api/";
  const playUrl = (mode) => `${SPACE_URL}play/?mode=${encodeURIComponent(mode)}`;

  function csrf() {
    const match = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function notice(text) {
    const el = banner && banner.querySelector(".mode-notice");
    if (!el) return;
    el.textContent = text;
    if (el.scrollIntoView) el.scrollIntoView({ block: "nearest" }); // The tile tapped may be far below.
  }

  function button(label, action, secondary) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.dataset.modeAction = action;
    if (secondary) b.className = "secondary";
    return b;
  }

  // "Playing at" and Spicy Only's tile, which is locked below Spicy.
  function renderLevel() {
    const line = document.getElementById("comfort-level");
    if (line && LEVEL_LABELS[state.level]) line.textContent = LEVEL_LABELS[state.level];
    // "Playing at: Sweet" only while Keep it sweet is on; nothing when everything is allowed.
    const comfortLine = document.getElementById("comfort-line");
    if (comfortLine) comfortLine.hidden = state.level !== "sweet";
    const locked = state.level !== "spicy";
    const tile = document.getElementById("mode-card-spicy");
    if (tile) {
      if (locked) tile.setAttribute("aria-disabled", "true");
      else tile.removeAttribute("aria-disabled");
    }
    const note = document.getElementById("spicy-lock-note");
    if (note) note.hidden = !locked;
  }

  function render() {
    renderLevel();
    if (!banner) return;
    banner.querySelector(".mode-now strong").textContent = LABELS[state.mode] || "";
    const pendingText = banner.querySelector(".mode-pending");
    const actions = banner.querySelector(".mode-actions");
    const pending = state.pending;
    if (!pending) {
      pendingText.textContent = "";
      actions.replaceChildren();
    } else if (pending.by_you) {
      pendingText.textContent = `Waiting for ${partner} to accept a switch to ${LABELS[pending.mode]}.`;
      actions.replaceChildren(button("Cancel", "cancel", true));
    } else {
      // Leaving a game deletes what the other hasn't seen yet (play.modes._leave).
      const clears = ["truth", "challenge"].includes(state.mode) ? "" : " Answers you haven't both seen in this game will go.";
      pendingText.textContent = `${partner} wants to switch to ${LABELS[pending.mode]}.${clears}`;
      actions.replaceChildren(button("Switch", "accept"), button("Keep playing", "decline", true));
    }
  }

  // A play page shows one mode; when the couple's mode changes, follow it.
  function follow() {
    const pageMode = document.body.dataset.playMode;
    if (pageMode && state.mode && state.mode !== pageMode) {
      window.location.assign(playUrl(state.mode));
    }
  }

  function apply(next) {
    state = next;
    render();
    follow();
  }

  // A switch both partners agreed to: everyone goes straight to the new
  // game, from whatever member page they're on (owner, 2026-10-29).
  function goToGame(mode) {
    if (!mode || document.body.dataset.playMode === mode) return;
    // In a game of their own pace (maybe in the middle of writing): they stay.
    if (document.body.dataset.ownPace) return;
    window.location.assign(playUrl(mode));
  }

  async function refresh() {
    const response = await fetch(`${SPACE_API}mode/`, { credentials: "same-origin" }).catch(() => null);
    if (response && response.ok) apply(await response.json());
  }

  async function send(body) {
    const response = await fetch(`${SPACE_API}mode/`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
      body: JSON.stringify(body),
    }).catch(() => null);
    if (!response) {
      notice("You're offline. Nothing was sent; please try again.");
      return;
    }
    const data = await response.json().catch(() => ({}));
    if (response.ok) {
      apply(data);
      if (body.action === "accept") goToGame(data.mode);
    } else if (response.status === 409 && data.state) {
      apply(data.state);
      notice("Something changed in the meantime. Here's the latest.");
    } else {
      notice(data.detail || "That didn't work. Please try again.");
    }
    return response.ok;
  }

  if (banner) {
    banner.addEventListener("click", (event) => {
      const action = event.target.dataset && event.target.dataset.modeAction;
      if (action) send({ action, version: state.version });
    });
  }

  window.addEventListener("couple-mode", (event) => {
    const n = event.detail || {};
    const label = LABELS[n.mode] || "";
    const texts = {
      started: n.by_you ? "" : `${partner} started ${label}.`,
      requested: "",
      switched: `Now playing ${label}.`,
      declined: n.by_you ? "" : `${partner} wants to keep playing for now.`,
      cancelled: n.by_you ? "" : `${partner} cancelled the switch.`,
      level: LEVEL_LABELS[n.level] ? `Now playing at ${LEVEL_LABELS[n.level]}.` : "",
    };
    notice(texts[n.event] || "");
    if (n.event === "switched") {
      goToGame(n.mode);
      return;
    }
    refresh();
  });

  // Back on the page after a while away: whatever changed meanwhile.
  window.addEventListener("meyou:back", refresh);

  renderLevel();

  // The mode menu: start or open the current mode, or ask to switch.
  window.modeBanner = {
    get state() {
      return state;
    },
    choose(mode) {
      if (OWN_PACE.includes(mode)) {
        window.location.href = playUrl(mode);
        return;
      }
      if (mode === "spicy" && state.level !== "spicy") {
        notice(LOCKED_MESSAGE);  // The server refuses it too.
      } else if (!state.mode || state.mode === mode) {
        window.location.href = playUrl(mode);
      } else if (state.pending) {
        notice("A switch is already waiting for an answer.");
      } else {
        send({ action: "request", mode, version: state.version });
      }
    },
  };
})();
