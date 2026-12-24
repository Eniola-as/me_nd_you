from importlib import import_module

from django.conf import settings


def email_delivery(request):
    return {"email_enabled": settings.EMAIL_ENABLED}


def time_zone_capture(request):
    """Whether the page should send the browser's time zone (accounts.time_zones).
    Checked only when a page asks. Not before the person has confirmed the
    current notice: until then the capture request would only be redirected
    to the consent page (found in the checkpoint 8 two-phone check)."""
    from .consents import missing_consents
    from .time_zones import needs_capture

    def capture():
        user = getattr(request, "user", None)
        return needs_capture(user) and not missing_consents(user)

    return {"time_zone_capture": capture}


def trail(request):
    """Whether the page notes buttons and errors (static/js/trail.js): only
    for someone who has agreed to the notice that says so."""
    from insights.steps import allowed

    return {"trail_on": lambda: allowed(request)}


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
