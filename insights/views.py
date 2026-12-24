import json
from functools import wraps

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import Http404, HttpResponse, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_POST

from . import figures, panel, steps
from .models import LookUp, Problem, Trail

# The older pages of numbers (docs/INSIGHTS_PLAN.md §6b): address part, title.
PAGES = {"": "Overview", "people": "People", "growth": "Growth", "play": "Play"}
TABS = [("insights", "/insights/", "Today"), ("stuck", "/insights/stuck/", "Stuck"),
        ("people", "/insights/people/", "People"), ("games", "/insights/games/", "Games"),
        ("health", "/insights/health/", "Health")]
MOST_SENT = 20_000


@csrf_protect
@require_POST
def trail(request):
    """The steps a page noted (static/js/trail.js). Always the same answer,
    and nothing is kept unless they agreed to it."""
    if steps.allowed(request) and len(request.body) <= MOST_SENT:
        try:
            sent = json.loads(request.body)
        except ValueError:
            sent = None
        steps.from_page(request, sent)
    return HttpResponse(status=204)


def _operator_only(request):
    """Anyone but a signed-in superuser gets the plain 404 of an unknown
    address, whatever the method: no sign-in redirect, no CSRF refusal."""
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated and user.is_superuser):
        raise Http404


def owner_page(*methods):
    """A page of the admin site: the owner's alone, never stored or indexed."""

    def wrap(view):
        @csrf_exempt  # Checked just below, but only once it's the owner: a 403 would tell outsiders the page exists.
        @never_cache
        @wraps(view)
        def page(request, *args, **kwargs):
            _operator_only(request)
            if request.method not in ("GET", "HEAD", *methods):
                return HttpResponseNotAllowed(["GET", "HEAD", *methods])
            with timezone.override(request.user.time_zone or settings.OWNER_TIME_ZONE):
                response = csrf_protect(view)(request, *args, **kwargs)
            response["X-Robots-Tag"] = "noindex, nofollow"
            return response
        return page
    return wrap


def _show(request, template, tab, **context):
    waiting = Problem.objects.filter(state=Problem.NEW).count()
    return render(request, f"insights/{template}.html", {
        "tabs": [{"href": href, "title": title, "current": key == tab, "n": waiting if key == "stuck" else 0}
                 for key, href, title in TABS],
        "now": timezone.localtime(), **context})


@owner_page()
def today(request):
    return _show(request, "today", "insights", title="Today", t=panel.today())


@owner_page()
def stuck(request):
    kind = request.GET.get("kind", "")
    return _show(request, "stuck", "stuck", title="Where people get stuck", **panel.stuck(kind))


@owner_page("POST")
def problem(request, problem_id):
    found = get_object_or_404(Problem, pk=problem_id)
    if request.method == "POST":
        state = request.POST.get("state")
        if state in dict(Problem.STATES):
            found.state = state
            found.fixed_at = timezone.now() if state == Problem.FIXED else None
            found.save(update_fields=["state", "fixed_at"])
        return redirect("insights_stuck")
    return _show(request, "problem", "stuck", title="Stuck", p=panel.one_problem(found))


@owner_page("POST")
def people(request):
    missing = False
    if request.method == "POST":
        user = get_user_model().objects.filter(email__iexact=request.POST.get("email", "").strip()).first()
        found = Trail.objects.filter(user=user).first() if user else None
        if found:
            LookUp.objects.create(by=request.user, trail=found)
            return redirect("insights_person", code=found.code)
        missing = True
    return _show(request, "people_list", "people", title="People", people=panel.people(), missing=missing,
                 lookups=LookUp.objects.count())


@owner_page()
def person(request, code):
    found = get_object_or_404(Trail, code=code)
    return _show(request, "person", "people", title=f"Person {found.code}", p=panel.person(found))


@owner_page()
def games(request):
    return _show(request, "games", "games", title="Games", g=panel.games())


@owner_page()
def health(request):
    return _show(request, "health", "health", title="Health", h=panel.health())


def _address(page):
    return f"/insights/numbers/{page}/" if page else "/insights/numbers/"


@owner_page()
def numbers(request, page=None):
    """The older pages: every total, over 7 or 30 days."""
    page = page or ""
    days = figures.range_from(request.GET.get("range"))
    tabs = [{"title": title, "href": _address(key), "current": key == page} for key, title in PAGES.items()]
    return render(request, f"insights/{page or 'overview'}.html", {
        "f": figures.build(days=days), "days": days, "tabs": tabs, "here": _address(page),
        "title": PAGES[page], "ranges": figures.RANGES,
    })


@csrf_exempt
def no_slash(request):
    """An address here without its slash: a 404 too, unless it's the owner
    (Django's own slash redirect would show outsiders it exists)."""
    _operator_only(request)
    return redirect(f"{request.path}/", permanent=True)
