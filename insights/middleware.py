import logging

from django.conf import settings
from django.utils import timezone

from accounts.consents import SESSION_KEY as CONSENT_SESSION_KEY

from . import counting, sources

logger = logging.getLogger(__name__)

# Never counted at all: the operator's pages, scheduled jobs and sockets.
NOT_COUNTED = ("/internal/", "/insights/", "/ws/")
# Not page loads: API calls, and what the service worker fetches by itself.
NOT_PAGES = ("/api/", "/offline/", "/service-worker.js")


class UsageCountingMiddleware:
    """Counts page loads, visits from ?ref= links and active days
    (docs/INSIGHTS_PLAN.md §3). Stores no IP address, path, user agent or
    referrer, and never creates a session or cookie for signed-out
    visitors. Also gives templates request.visit_source, the source to pass
    on to sign-up (insights.sources). Counting never breaks a request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.visit_source = sources.carried(request)
        response = self.get_response(request)
        try:
            self._count(request, response)
        except Exception:
            logger.exception("Couldn't count a request for Insights.")
        return response

    def _count(self, request, response):
        path = request.path
        if path.startswith(NOT_COUNTED + (settings.STATIC_URL, "/" + settings.ADMIN_URL)):
            return
        today = timezone.now().date()
        user = getattr(request, "user", None)
        signed_in = bool(user and user.is_authenticated)
        ok = response.status_code < 400
        if (request.method == "GET" and response.status_code == 200 and not path.startswith(NOT_PAGES)
                and response.get("Content-Type", "").startswith("text/html")):
            counting.bump(today, "page_views:signed_in" if signed_in else "page_views:signed_out")
        if request.method == "GET" and ok and not path.startswith(NOT_PAGES) and sources.VISIT_PARAM in request.GET:
            counting.bump(today, f"visits_from:{sources.normalize(request.GET[sources.VISIT_PARAM])}")
        if request.method == "GET" and ok and not path.startswith(NOT_PAGES) and request.GET.get("src") == "pwa":
            # The installed app's start address (static/manifest.json): an
            # open from the home screen. Nothing about who.
            counting.bump(today, "opens:home_screen")
        if signed_in and ok and request.session.get(CONSENT_SESSION_KEY) == settings.POLICY_VERSION:
            counting.mark_active(request, today)
