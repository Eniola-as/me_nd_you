// The shared game mode on member pages (static/js/mode-banner.js), run in a
// sandbox with a fake page. When a switch is agreed, both partners go
// straight to the new game, from whatever member page they're on.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SOURCE = fs.readFileSync(path.join(__dirname, "../../static/js/mode-banner.js"), "utf8");

function element() {
  return { textContent: "", dataset: {}, replaceChildren() {}, addEventListener() {}, querySelector: () => element() };
}

function load({ page = "space", state = { mode: "questions", version: 3, pending: null }, server = {}, elements = {} } = {}) {
  const listeners = {};
  const visited = [];
  const fetched = [];
  const banner = { ...element(), dataset: { partner: "Ben" }, addEventListener: (t, fn) => (listeners[`banner:${t}`] = fn) };
  // The space this page belongs to (game/_mode_banner.html).
  const space = { dataset: { spaceUrl: "/s/abc/", spaceApi: "/api/s/abc/" } };
  const sandbox = {
    document: {
      body: { dataset: page === "play" ? { playMode: state.mode } : {} },
      cookie: "csrftoken=t",
      getElementById: (id) => (id === "mode-banner" ? banner : id === "mode-state" ? { textContent: JSON.stringify(state) }
        : id === "mode-space" ? space : elements[id] || null),
      createElement: () => element(),
    },
    window: {
      addEventListener: (t, fn) => (listeners[t] = fn),
      location: { assign: (url) => visited.push(url), set href(url) { visited.push(url); } },
    },
    fetch: async (url, options = {}) => {
      fetched.push(url);
      const reply = server[options.method || "GET"] || { ok: true, status: 200, body: state };
      return { ok: reply.ok, status: reply.status, json: async () => reply.body };
    },
    JSON,
    encodeURIComponent,
  };
  sandbox.window.document = sandbox.document;
  vm.runInNewContext(SOURCE, sandbox);
  const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
  return { sandbox, listeners, visited, fetched, settle };
}

const switched = { mode: "truth", version: 4, pending: null };

test("when the partner accepts your switch, you go straight to the new game from the space page", async () => {
  const { listeners, visited, settle } = load({ page: "space", server: { GET: { ok: true, status: 200, body: switched } } });
  listeners["couple-mode"]({ detail: { event: "switched", mode: "truth", by_you: false } });
  await settle();
  assert.deepEqual(visited, ["/s/abc/play/?mode=truth"]);
});

test("...and from the game menu", async () => {
  const { listeners, visited, settle } = load({ page: "menu", server: { GET: { ok: true, status: 200, body: switched } } });
  listeners["couple-mode"]({ detail: { event: "switched", mode: "truth", by_you: false } });
  await settle();
  assert.deepEqual(visited, ["/s/abc/play/?mode=truth"]);
});

test("accepting a switch takes you to the new game too", async () => {
  const pending = { mode: "questions", version: 3, pending: { mode: "truth", by_you: false } };
  const { listeners, visited, fetched, settle } = load({ page: "menu", state: pending, server: { POST: { ok: true, status: 200, body: switched } } });
  listeners["banner:click"]({ target: { dataset: { modeAction: "accept" } } });
  await settle();
  await settle();
  assert.deepEqual(visited, ["/s/abc/play/?mode=truth"]);
  assert.deepEqual(fetched, ["/api/s/abc/mode/"]);  // This space's API only.
});

test("declining, a cancelled request or a new request moves nobody", async () => {
  for (const event of ["declined", "cancelled", "requested"]) {
    const { listeners, visited, settle } = load({ page: "space" });
    listeners["couple-mode"]({ detail: { event, mode: "truth", by_you: false } });
    await settle();
    assert.deepEqual(visited, [], event);
  }
});

// Comfort levels (owner, 2026-11-26): "Playing at" follows the couple's
// level live, and Spicy Only's tile locks below Spicy.
function tile() {
  const attributes = {};
  return {
    attributes,
    setAttribute: (name, value) => (attributes[name] = value),
    removeAttribute: (name) => delete attributes[name],
  };
}

test("a level change updates 'Playing at' and the Spicy Only tile, without naming anyone", async () => {
  const line = { ...element(), textContent: "Sweet" };
  const comfortLine = { hidden: false };  // "Playing at: …", shown only while Sweet.
  const spicyTile = tile();
  const lockNote = { hidden: false };
  const atSpicy = { mode: "questions", version: 3, pending: null, level: "spicy" };
  const { listeners, visited, settle } = load({
    page: "menu", state: { mode: "questions", version: 3, pending: null, level: "sweet" },
    server: { GET: { ok: true, status: 200, body: atSpicy } },
    elements: { "comfort-level": line, "comfort-line": comfortLine, "mode-card-spicy": spicyTile,
      "spicy-lock-note": lockNote },
  });
  assert.equal(line.textContent, "Sweet");
  assert.equal(comfortLine.hidden, false);
  assert.equal(spicyTile.attributes["aria-disabled"], "true");
  listeners["couple-mode"]({ detail: { event: "level", level: "spicy", mode: "questions" } });
  await settle();
  assert.equal(comfortLine.hidden, true);  // "Keep it sweet" off for both: no line.
  assert.equal(spicyTile.attributes["aria-disabled"], undefined);
  assert.equal(lockNote.hidden, true);
  assert.deepEqual(visited, []);
});

test("a play page follows the couple to Questions when Spicy Only locks", async () => {
  const { listeners, visited, settle } = load({
    page: "play", state: { mode: "spicy", version: 3, pending: null, level: "spicy" },
    server: { GET: { ok: true, status: 200, body: { mode: "questions", version: 4, pending: null, level: "sweet" } } },
  });
  listeners["couple-mode"]({ detail: { event: "level", level: "sweet", mode: "questions" } });
  await settle();
  assert.deepEqual(visited, ["/s/abc/play/?mode=questions"]);
});

test("choosing a locked Spicy Only explains instead of asking the partner", async () => {
  const { sandbox, visited, settle } = load({ page: "menu", state: { mode: "questions", version: 3, pending: null, level: "sweet" } });
  let posted = false;
  sandbox.fetch = async () => { posted = true; return { ok: true, status: 200, json: async () => ({}) }; };
  sandbox.window.modeBanner.choose("spicy");
  await settle();
  assert.equal(posted, false);
  assert.deepEqual(visited, []);
});
