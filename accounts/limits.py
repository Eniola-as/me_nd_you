"""Who a rate limit counts (owner, 2026-12-24), and the limits themselves.

Every visitor reaches the app through Render's proxy, so counting by the
connecting address put everyone in the same bucket: ten sign-ins a minute
for the whole world, then "Too many attempts" for whoever came next. Now:

- Someone signed in is counted as themselves.
- Anyone else is counted by the address Cloudflare reports for them, which
  is only read on Render, where every request comes through Cloudflare.
- That address isn't proof of anything, so it's never the only limit. Wrong
  passwords are also counted per account, and pages that hash a password
  have a limit for everyone together, which the server needs anyway.

Counts are in this one process's memory (docs/DEPLOYMENT.md)."""

import hashlib
import ipaddress
import logging
import time

from django.conf import settings
from django.core.cache import cache
from rest_framework.throttling import SimpleRateThrottle

logger = logging.getLogger(__name__)
_told = {"yet": False}

# Wrong passwords for one account, from anywhere.
ACCOUNT_TRIES, ACCOUNT_WINDOW = 20, 15 * 60


def address_of(request):
    """The visitor's address as Cloudflare reports it, or None. A home's
    IPv6 addresses count as one."""
    if not settings.BEHIND_CLOUDFLARE:
        return None
    given = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
    if not _told["yet"]:  # Once per start, and never the address itself.
        _told["yet"] = True
        logger.info("Rate limits tell visitors apart: %s", "yes" if given else "no, Cloudflare's header is missing")
    try:
        address = ipaddress.ip_address(given)
    except ValueError:
        return None
    if address.version == 6:
        return str(ipaddress.ip_network((address, 64), strict=False).network_address)
    return str(address)


class ClientRateThrottle(SimpleRateThrottle):
    """Per-client limit for one scope (rates are set in settings)."""

    def get_ident(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            return f"user-{user.pk}"
        return address_of(request) or super().get_ident(request)

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class EveryoneThrottle(SimpleRateThrottle):
    """All visitors together, for pages that hash a password: each takes a
    good part of a second of this small server."""

    scope = "password_pages"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": "everyone"}


def _account_key(email):
    digest = hashlib.sha256(str(email or "").strip().casefold().encode()).hexdigest()[:32]
    return f"accounts:wrong-password:{digest}"


def account_blocked(email):
    """Too many wrong passwords for this address lately. The same whether or
    not there's an account, so it never tells which."""
    count, until = cache.get(_account_key(email), (0, 0))
    return count >= ACCOUNT_TRIES and until > time.time()


def wrong_password(email):
    key, now = _account_key(email), time.time()
    count, until = cache.get(key, (0, 0))
    if until <= now:
        count, until = 0, now + ACCOUNT_WINDOW
    cache.set(key, (count + 1, until), until - now)


def right_password(email):
    cache.delete(_account_key(email))
