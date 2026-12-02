from importlib import import_module

from django.conf import settings


def email_delivery(request):
    return {"email_enabled": settings.EMAIL_ENABLED}


def time_zone_capture(request):
    """Whether the page should send the browser's time zone (accounts.time_zones).
    Checked only when a page asks."""
    from .time_zones import needs_capture

    return {"time_zone_capture": lambda: needs_capture(getattr(request, "user", None))}


def database_reset_notice(request):
    if not settings.DATABASE_RESET_NOTICE:
        return {"database_reset_notice": False}
    return {"database_reset_notice": True, "old_beta_session": _has_old_session(request)}


def _has_old_session(request):
    """A session cookie the database doesn't know came from the pre-reset
    app. The cookie is HttpOnly, so only the server can check it."""
    key = request.COOKIES.get(settings.SESSION_COOKIE_NAME)
    if not key:
        return False
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return False
    return not import_module(settings.SESSION_ENGINE).SessionStore().exists(key)
