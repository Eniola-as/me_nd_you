// Runs tools/gmail_sender.gs in Node with stand-ins for Google's services.
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function load({ key = "the-key", left = 100, refuse = false } = {}) {
  const store = key ? { KEY: key } : {}, cache = {}, sent = [], log = [];
  const google = {
    PropertiesService: { getScriptProperties: () => ({ getProperty: (k) => store[k] || null, setProperty: (k, v) => { store[k] = v; } }) },
    CacheService: { getScriptCache: () => ({ get: (k) => cache[k] || null, put: (k, v) => { cache[k] = v; }, remove: (k) => { delete cache[k]; } }) },
    MailApp: { getRemainingDailyQuota: () => left - sent.length, sendEmail: (m) => { if (refuse) throw new Error("no"); sent.push(m); } },
    // Google answers with signed bytes, -128 to 127.
    Utilities: { Charset: { UTF_8: "utf8" }, getUuid: () => crypto.randomUUID(),
      computeHmacSha256Signature: (text, k) => [...crypto.createHmac("sha256", k).update(text, "utf8").digest()].map((b) => (b > 127 ? b - 256 : b)) },
    ContentService: { MimeType: { JSON: "json" }, createTextOutput: (t) => ({ setMimeType: () => t }) },
    console: { log: (t) => log.push(t) },
  };
  const box = vm.createContext(google);
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../../tools/gmail_sender.gs"), "utf8"), box);
  return { sent, store, log, makeKey: () => box.makeKey(), post: (body) => JSON.parse(box.doPost({ postData: { contents: body } })) };
}
module.exports = { load };

if (require.main === module) {
  const script = load({ key: process.argv[2] });
  const answer = script.post(fs.readFileSync(0, "utf8"));
  process.stdout.write(JSON.stringify({ answer, sent: script.sent }));
}
