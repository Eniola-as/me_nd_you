// Me & You: sends the app's account emails (password resets and the like)
// from your own Gmail. Set-up steps: docs/DEPLOYMENT.md, "Email through Gmail".
//
// It can only send. It can't read, search or delete anything in your mail.
// Only the app can use it: every request is signed with a key that lives in
// two places, here and in Render.

var KEEP_FOR_RESETS = 30; // Of Gmail's daily emails, kept for the ones that matter.

// Run this once. It asks for permission to send, then shows your key.
function makeKey() {
  var store = PropertiesService.getScriptProperties();
  if (!store.getProperty("KEY")) store.setProperty("KEY", Utilities.getUuid() + Utilities.getUuid());
  console.log("Emails you can still send today: " + MailApp.getRemainingDailyQuota());
  console.log("Your key, for EMAIL_API_KEY in Render: " + store.getProperty("KEY"));
}

function doPost(e) {
  var result;
  try {
    result = send(JSON.parse(e.postData.contents));
  } catch (error) {
    result = { ok: false, error: "failed" };
  }
  return ContentService.createTextOutput(JSON.stringify(result)).setMimeType(ContentService.MimeType.JSON);
}

function send(request) {
  var key = PropertiesService.getScriptProperties().getProperty("KEY");
  if (!key) return { ok: false, error: "no_key" };
  if (!same(String(request.signature), sign(String(request.message), key))) return { ok: false, error: "bad_signature" };

  var mail = JSON.parse(request.message);
  if (!(Math.abs(Date.now() / 1000 - mail.at) < 300)) return { ok: false, error: "too_old" };
  if (!/^[^\s,;<>"]+@[^\s,;<>"]+$/.test(mail.to)) return { ok: false, error: "bad_address" };

  var sent = CacheService.getScriptCache();
  if (sent.get(mail.id)) return { ok: true }; // The same request again: it already went.
  if (MailApp.getRemainingDailyQuota() <= (mail.urgent ? 0 : KEEP_FOR_RESETS)) return { ok: false, error: "daily_limit" };

  sent.put(mail.id, "1", 900);
  try {
    var message = { to: mail.to, subject: mail.subject, body: mail.text, htmlBody: mail.html, name: "Me & You" };
    if (mail.replyTo) message.replyTo = mail.replyTo;
    MailApp.sendEmail(message);
  } catch (error) {
    sent.remove(mail.id);
    return { ok: false, error: "gmail_refused" };
  }
  return { ok: true };
}

function sign(text, key) {
  return Utilities.computeHmacSha256Signature(text, key, Utilities.Charset.UTF_8)
    .map(function (byte) { return ("0" + (byte & 255).toString(16)).slice(-2); }).join("");
}

function same(a, b) { // Takes as long whether or not they match.
  var different = a.length ^ b.length;
  for (var i = 0; i < b.length; i++) different |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return different === 0;
}
