from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

from . import figures

# The four Insights pages (docs/INSIGHTS_PLAN.md §6b): address part, title.
PAGES = {"": "Overview", "people": "People", "growth": "Growth", "play": "Play"}


def _operator_only(request):
    """Anyone but a signed-in superuser gets the plain 404 of an unknown
    address, whatever the method: no sign-in redirect, no CSRF refusal."""
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated and user.is_superuser):
        raise Http404


def _address(page):
    return f"/insights/{page}/" if page else "/insights/"


@csrf_exempt  # Read-only; and a CSRF 403 would tell outsiders the page exists.
@never_cache
def insights_page(request, page=""):
    """A private Insights page: totals only."""
    _operator_only(request)
    if request.method not in ("GET", "HEAD"):
        return HttpResponseNotAllowed(["GET", "HEAD"])
    days = figures.range_from(request.GET.get("range"))
    tabs = [{"title": title, "href": _address(key), "current": key == page} for key, title in PAGES.items()]
    response = render(request, f"insights/{page or 'overview'}.html", {
        "f": figures.build(days=days), "days": days, "tabs": tabs, "here": _address(page),
        "title": PAGES[page], "ranges": figures.RANGES,
    })
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@csrf_exempt
def insights_no_slash(request, page=""):
    """An Insights address without the slash: a 404 too, unless it's the
    operator (Django's own slash redirect would show outsiders it exists)."""
    _operator_only(request)
    return redirect(_address(page), permanent=True)
