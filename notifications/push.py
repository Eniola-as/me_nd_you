"""Web Push: an alert on a member's devices when something new happens while
they're not in the app (even with it closed, where the browser supports it:
on iPhone only for the app added to the home screen, iOS 16.4+).

Needs VAPID keys in the environment (VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY;
`python manage.py generate_vapid_keys`). Without them push is off and
everything else works. Delivery is up to each browser's push service, so it
isn't guaranteed. The text never has names or content."""

import ipaddress
import json
import logging
import threading
from urllib.parse import urlsplit

from django.conf import settings
from django.db import connections
from django.utils import timezone
from pywebpush import WebPushException, webpush

from .models import PushSubscription

logger = logging.getLogger(__name__)

# Push services need an answer within a few seconds; a slow one shouldn't
# hold a thread for long.
TIMEOUT_SECONDS = 10
TTL_SECONDS = 24 * 60 * 60  # Not delivered within a day: drop it.
GONE = {404, 410}  # The browser unsubscribed: forget the device.
PUSH_ENDPOINT_HOSTS = {
    "fcm.googleapis.com",
    "web.push.apple.com",
}
# Subdomains only: each suffix starts with a dot, so the match is on a label
# boundary (evilpush.services.mozilla.com is refused).
PUSH_ENDPOINT_HOST_SUFFIXES = (".push.services.mozilla.com", ".notify.windows.com")


def _is_ip_address(host):
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return host.isdigit()  # A bare number is an IPv4 address to some clients.
    return True


def valid_endpoint(endpoint):
    """Only allow HTTPS endpoints operated by supported browser push services:
    a named host (never an IP address) on the default port."""
    if not isinstance(endpoint, str) or len(endpoint) > 1000:
        return False
    try:
        parsed = urlsplit(endpoint)
        host = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and host
        and not _is_ip_address(host)
        and (host in PUSH_ENDPOINT_HOSTS or host.endswith(PUSH_ENDPOINT_HOST_SUFFIXES))
        and port in (None, 443)
        and parsed.username is None
        and parsed.password is None
        and not parsed.fragment
    )


def enabled():
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def run(fn):
    """Send off the request thread, so a slow push service never slows the
    app (tests replace this to run straight away)."""

    def target():
        try:
            fn()
        finally:
            connections.close_all()  # This thread's own database connection.

    threading.Thread(target=target, daemon=True).start()


def notify_user(user_id, space_id, kind, url):
    """Alert the person's devices about something in this space."""
    from chat import presence
    from couples.models import FRIENDS, Couple

    from .models import Notification
    from .services import ALERT_AGAIN, CHAT, PUSH_TEXT, PUSH_TEXT_FRIENDS

    if not enabled():
        return
    # In this space right now: they see it there, so no alert. (In another
    # of their spaces they don't, so they still get one.)
    if presence.status(user_id, space_id)["online"]:
        # If they leave without seeing it, the next one alerts straight away.
        Notification.objects.filter(user_id=user_id, couple_id=space_id, kind=kind, read_at__isnull=True).update(
            alerted_at=timezone.now() - ALERT_AGAIN)
        return
    if kind != CHAT and _night(user_id, space_id):
        Notification.objects.filter(user_id=user_id, couple_id=space_id, kind=kind, read_at__isnull=True).update(held=True)
        return
    friends = Couple.objects.filter(pk=space_id, kind=FRIENDS).exists()
    texts = PUSH_TEXT_FRIENDS if friends else PUSH_TEXT
    # One alert per kind and space: a newer one replaces only its own space's.
    send_text(user_id, texts.get(kind, "Something new in your space."), url, f"{kind}-{space_id}")


def _night(user_id, space_id, now=None):
    """22:00 to 08:00 where this person is (their zone, else the space's)."""
    from django.contrib.auth import get_user_model
    from django.utils import timezone

    from couples.models import Couple
    from play import daily_push

    user = get_user_model().objects.filter(pk=user_id).first()
    space = Couple.objects.filter(pk=space_id).first()
    return bool(user and space and daily_push.quiet(daily_push._local(user, space, now or timezone.now())))


def send_held(now=None):
    """In the morning, one alert per person and space for what came up at
    night and is still unread (play.daily_push's hourly job). Returns how
    many went out."""
    from couples.models import FRIENDS, Couple

    from .models import Notification
    from .services import PUSH_TEXT, PUSH_TEXT_FRIENDS, url_for

    sent = 0
    held = Notification.objects.filter(held=True)
    for user_id, space_id in list(held.order_by().values_list("user_id", "couple_id").distinct()):
        if _night(user_id, space_id, now):
            continue
        mine = held.filter(user_id=user_id, couple_id=space_id)
        waiting = list(mine.filter(read_at__isnull=True))
        # Claimed first, so two runs at once can't both send it.
        if not mine.update(held=False) or not waiting:
            continue
        if len(waiting) == 1:
            note = waiting[0]
            friends = Couple.objects.filter(pk=space_id, kind=FRIENDS).exists()
            body = (PUSH_TEXT_FRIENDS if friends else PUSH_TEXT).get(note.kind, "Something new in your space.")
            url = url_for(note.kind, note.mode, space_id)
        else:
            body, url = "A few things happened while you slept.", f"/s/{space_id}/"
        sent += bool(send_text(user_id, body, url, f"morning-{space_id}"))
    return sent


def send_text(user_id, body, url, tag):
    """Alert all of a person's devices. True if it went to at least one (push
    is set up and they have a device with notifications on). The body must
    hold no names or content."""
    if not enabled():
        return False
    subscriptions = list(PushSubscription.objects.filter(user_id=user_id))
    if not subscriptions:
        return False
    payload = json.dumps({"title": "Me & You", "body": body, "url": url, "tag": tag})
    run(lambda: _send_all(subscriptions, payload))
    return True


def _send_all(subscriptions, payload):
    from insights.counting import count_push

    for subscription in subscriptions:
        if not valid_endpoint(subscription.endpoint):
            PushSubscription.objects.filter(pk=subscription.pk).delete()
            logger.warning("Skipped a push subscription with an unsupported endpoint.")
            continue
        try:
            webpush(
                subscription_info={"endpoint": subscription.endpoint,
                                   "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth}},
                data=payload,
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": settings.VAPID_SUBJECT},
                ttl=TTL_SECONDS,
                timeout=TIMEOUT_SECONDS,
            )
            count_push("sent")
        except WebPushException as error:
            status = getattr(error.response, "status_code", None)
            count_push("off" if status in GONE else "failed")
            if status in GONE:
                PushSubscription.objects.filter(pk=subscription.pk).delete()
            else:
                logger.warning("A push notification couldn't be sent (status %s).", status)
        except Exception:  # A push must never break anything else.
            logger.exception("A push notification couldn't be sent.")
