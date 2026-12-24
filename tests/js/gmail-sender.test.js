// The script that sends account emails from the owner's Gmail (2026-12-24).
const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const { load } = require("./gmail-sender-run.js");

function request(over = {}, key = "the-key") {
  const message = JSON.stringify({ id: "1", at: Date.now() / 1000, to: "ann@example.com", subject: "Reset", text: "Link", html: "<p>Link</p>",
    replyTo: "me@example.com", urgent: true, ...over });
  return JSON.stringify({ message, signature: crypto.createHmac("sha256", key).update(message).digest("hex") });
}

test("a signed request sends one email, as Me & You", () => {
  const s = load();
  assert.deepEqual(s.post(request()), { ok: true });
  assert.equal(JSON.stringify(s.sent), JSON.stringify([{ to: "ann@example.com", subject: "Reset", body: "Link", htmlBody: "<p>Link</p>", name: "Me & You", replyTo: "me@example.com" }]));
});

test("nobody without the key can send", () => {
  const s = load();
  const changed = JSON.parse(request());
  changed.message = changed.message.replace("ann@", "eve@");
  for (const body of [request({}, "guess"), JSON.stringify(changed), JSON.stringify({ message: "{}" }), JSON.stringify({ message: "{}", signature: "" })])
    assert.deepEqual(s.post(body), { ok: false, error: "bad_signature" });
  assert.deepEqual(s.post("not json"), { ok: false, error: "failed" });
  assert.deepEqual(load({ key: "" }).post(request({}, "")), { ok: false, error: "no_key" });
  assert.equal(s.sent.length, 0);
});

test("a copied request can't send again, or later", () => {
  const s = load();
  const body = request();
  s.post(body);
  assert.deepEqual(s.post(body), { ok: true });
  assert.equal(s.sent.length, 1);
  assert.deepEqual(s.post(request({ id: "2", at: Date.now() / 1000 - 301 })), { ok: false, error: "too_old" });
  assert.deepEqual(s.post(request({ id: "3", at: "soon" })), { ok: false, error: "too_old" });
});

test("one address only", () => {
  const s = load();
  for (const to of ["a@x.com,b@x.com", "a@x.com; b@x.com", "Ann <a@x.com>", "", null]) assert.equal(s.post(request({ to })).error, "bad_address");
});

test("the last 30 of the day are kept for resets", () => {
  assert.equal(load({ left: 30 }).post(request({ urgent: false })).error, "daily_limit");
  assert.equal(load({ left: 31 }).post(request({ urgent: false })).ok, true);
  assert.equal(load({ left: 1 }).post(request()).ok, true);
  assert.equal(load({ left: 0 }).post(request()).error, "daily_limit");
});

test("when Gmail refuses, the same request may try again", () => {
  const s = load({ refuse: true });
  const body = request();
  assert.equal(s.post(body).error, "gmail_refused");
  assert.equal(s.post(body).error, "gmail_refused");
});

test("the key is made once, and is long", () => {
  const s = load({ key: "" });
  s.makeKey();
  const key = s.store.KEY;
  s.makeKey();
  assert.equal(s.store.KEY, key);
  assert.equal(key.length, 72);
  assert.ok(s.log.some((line) => line.endsWith(key)));
});
