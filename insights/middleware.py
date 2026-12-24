import logging
import os
import time

from django.conf import settings
from django.utils import timezone

from accounts.consents import SESSION_KEY as CONSENT_SESSION_KEY

from . import counting, sources, speed, steps
from .models import Release

logger = logging.getLogger(__name__)

# Never counted at all: the operator's pages, scheduled jobs and sockets.
NOT_COUNTED = ("/internal/", "/insights/", "/ws/")
# Not page loads: API calls, and what the service worker fetches by itself.
NOT_PAGES = ("/api/", "/offline/", "/service-worker.js")


# The pages between the front page and an account (insights.panel).
DOOR = ("landing", "start", "register")


class UsageCountingMiddleware:
    """Counts page loads, visits from ?ref= links and active days
    (docs/INSIGHTS_PLAN.md §3). Counts store no IP address, path, user agent
    or referrer, and never creates a session or cookie for signed-out
    visitors. For someone signed in, the screen goes under their code
    (insights.steps). Also gives templates request.visit_source, the source to pass
    on to sign-up (insights.sources). Counting never breaks a request."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.release_noted = False

    def _note_release(self):
        """When this version first answered anyone (insights.panel's Health)."""
        self.release_noted = True
        commit = os.environ.get("RENDER_GIT_COMMIT", "")[:40]
        if commit:
            Release.objects.get_or_create(commit=commit, defaults={"at": timezone.now()})

    def __call__(self, request):
        request.visit_source = sources.carried(request)
        started = time.perf_counter()
        response = self.get_response(request)
        took = time.perf_counter() - started
        try:
            self._count(request, response, took)
        except Exception:
            logger.exception("Couldn't count a request for Insights.")
        return response

    def _count(self, request, response, took=0.0):
        path = request.path
        if path.startswith(NOT_COUNTED + (settings.STATIC_URL, "/" + settings.ADMIN_URL)):
            return
        if not self.release_noted:
            self._note_release()
        today = timezone.now().date()
        user = getattr(request, "user", None)
        signed_in = bool(user and user.is_authenticated)
        ok = response.status_code < 400
        if (request.method == "GET" and response.status_code == 200 and not path.startswith(NOT_PAGES)
                and response.get("Content-Type", "").startswith("text/html")):
            counting.bump(today, "page_views:signed_in" if signed_in else "page_views:signed_out")
            speed.note(took, today)
            name = request.resolver_match.url_name if request.resolver_match else None
            if not signed_in and name in DOOR:
                counting.bump(today, f"door:{name}")  # The way in: page loads, nobody noted.
        if request.method == "GET" and ok and not path.startswith(NOT_PAGES) and sources.VISIT_PARAM in request.GET:
            counting.bump(today, f"visits_from:{sources.normalize(request.GET[sources.VISIT_PARAM])}")
        if request.method == "GET" and ok and not path.startswith(NOT_PAGES) and request.GET.get("src") == "pwa":
            # The installed app's start address (static/manifest.json): an
            # open from the home screen. Nothing about who.
            counting.bump(today, "opens:home_screen")
        if signed_in:
            steps.note_request(request, response, home_screen=request.GET.get("src") == "pwa")
        if signed_in and ok and request.session.get(CONSENT_SESSION_KEY) == settings.POLICY_VERSION:
            counting.mark_active(request, today)
