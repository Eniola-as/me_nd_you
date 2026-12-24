"""Send account emails from the owner's own Gmail (owner, 2026-12-24, after
Brevo closed the account). Gmail has no plain HTTPS send for an app without a
Google project, and Render's free tier blocks SMTP, so a small Apps Script of
the owner's (tools/gmail_sender.gs) does the sending: we POST it a signed
message, and it can do nothing but send.

The key never travels: each request carries an HMAC of its body, the time and
an id the script uses once. Gmail allows 100 recipients a day; the script
keeps the last 30 for emails marked urgent (accounts.emails.URGENT)."""

import hashlib
import hmac
import json
import time
import uuid
from email.utils import parseaddr
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

TIMEOUT = 25  # Seconds. Apps Script usually takes 1 to 5.


class GmailSendError(Exception):
    """Says why in one word from the script. Never holds the message."""


def valid_script_url(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc == "script.google.com" and \
        parts.path.startswith("/macros/s/") and parts.path.endswith("/exec")


def signature(message, key):
    return hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()


def _call(body):
    """Google runs the script on the POST, then answers with a redirect to a
    page that holds its reply, to be fetched with GET."""
    response = requests.post(settings.EMAIL_SCRIPT_URL, data=body, timeout=TIMEOUT, allow_redirects=False,
                             headers={"Content-Type": "application/json"})
    if response.status_code in (302, 303):
        reply_at = urlsplit(response.headers.get("Location", ""))
        if reply_at.scheme != "https" or reply_at.netloc != "script.googleusercontent.com":
            raise GmailSendError("unexpected_redirect")
        response = requests.get(reply_at.geturl(), timeout=TIMEOUT, allow_redirects=False)
    if response.status_code != 200:
        raise GmailSendError(f"http_{response.status_code}")
    try:
        reply = response.json()
    except ValueError:  # Google's own error page: the script isn't deployed for "Anyone", or lost its permission.
        raise GmailSendError("not_the_script") from None
    if not isinstance(reply, dict) or reply.get("ok") is not True:
        error = reply.get("error") if isinstance(reply, dict) else None
        raise GmailSendError(error if isinstance(error, str) and error.isidentifier() else "failed")


class EmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        sent = 0
        for email in email_messages or []:
            try:
                self._send(email)
                sent += 1
            except (GmailSendError, requests.RequestException) as error:
                if not self.fail_silently:
                    # Not chained: a request error can name the script's address.
                    raise GmailSendError(str(error) if isinstance(error, GmailSendError)
                                         else type(error).__name__) from None
        return sent

    def _send(self, email):
        html = next((body for body, kind in getattr(email, "alternatives", []) if kind == "text/html"), None)
        for address in email.recipients():
            message = json.dumps({
                "id": uuid.uuid4().hex,
                "at": int(time.time()),
                "to": parseaddr(address)[1],
                "subject": email.subject,
                "text": email.body,
                "html": html,
                "replyTo": parseaddr(email.reply_to[0])[1] if email.reply_to else None,
                "urgent": bool(getattr(email, "urgent", False)),
            })
            _call(json.dumps({"message": message, "signature": signature(message, settings.EMAIL_API_KEY)}))
