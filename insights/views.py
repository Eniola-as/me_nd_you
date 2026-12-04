from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

from . import figures


def _operator_only(request):
    """Anyone but a signed-in superuser gets the plain 404 of an unknown
    address, whatever the method: no sign-in redirect, no CSRF refusal."""
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated and user.is_superuser):
        raise Http404


@csrf_exempt  # Read-only; and a CSRF 403 would tell outsiders the page exists.
@never_cache
def insights_page(request):
    """The private Insights page (docs/INSIGHTS_PLAN.md): totals only."""
    _operator_only(request)
    if request.method not in ("GET", "HEAD"):
        return HttpResponseNotAllowed(["GET", "HEAD"])
    response = render(request, "insights/insights.html", {"f": figures.build()})
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@csrf_exempt
def insights_no_slash(request):
    """/insights without the slash: a 404 too, unless it's the operator."""
    _operator_only(request)
    return redirect("/insights/", permanent=True)
