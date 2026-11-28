import logging
from functools import wraps

from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.http import Http404, HttpResponse
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET, require_http_methods

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle, UserRateThrottle

from couples.access import landing_space, space_for, space_member_required, space_url
from couples.models import FRIENDS
from game.levels import SWEET
from notifications import services as notifications
from play import comfort, history, modes
from play.games import get_game
from play.services import add_custom_card

from .models import CustomQuestion
from .serializers import QuestionInputSerializer
from .truth_or_dare import MODE as TRUTH_OR_DARE, classify

logger = logging.getLogger(__name__)


class ClientRateThrottle(SimpleRateThrottle):
    """Per-client limit for one scope (rates are set in settings).

    Clients are identified by address (see REST_FRAMEWORK["NUM_PROXIES"]).
    Counts live in Django's default cache, which is in-memory and therefore
    per process: a scaled deployment needs a shared cache for these to hold.
    """

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class SpaceCustomQuestionRateThrottle(UserRateThrottle):
    scope = "space_custom_questions"


class SpaceModeRateThrottle(UserRateThrottle):
    scope = "space_mode"


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([SpaceModeRateThrottle])
def space_mode(request, space_id):
    """This space's shared game mode (play.modes): GET it, or POST
    {"action": "start"|"request"|"accept"|"decline"|"cancel", "mode", "version"}.
    A stale version answers 409 with the latest state. Not a member: 404."""
    couple = space_for(request.user, space_id).couple
    if request.method == "GET":
        return Response(modes.snapshot(couple, request.user))
    action, mode, version = request.data.get("action"), request.data.get("mode"), request.data.get("version")
    try:
        if action == "start":
            state = modes.start(request.user, couple, mode)
        elif not isinstance(version, int):
            return Response({"detail": "Send the version you last saw."}, status=status.HTTP_400_BAD_REQUEST)
        elif action == "request":
            state = modes.request_switch(request.user, couple, mode, version)
        elif action in ("accept", "decline"):
            state = modes.respond(request.user, couple, action == "accept", version)
        elif action == "cancel":
            state = modes.cancel(request.user, couple, version)
        else:
            return Response({"detail": "Unknown action."}, status=status.HTTP_400_BAD_REQUEST)
    except modes.Stale as stale:
        return Response({"detail": "The mode changed.", "state": stale.snapshot}, status=status.HTTP_409_CONFLICT)
    except modes.Invalid as error:
        return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)
    except modes.Forbidden:  # Left the space a moment ago.
        raise Http404() from None
    return Response(state)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([SpaceCustomQuestionRateThrottle])
def add_space_custom_question(request, space_id):
    """Add a question to this space (not a member: 404). Session
    authentication enforces the CSRF token."""
    couple = space_for(request.user, space_id).couple
    serializer = QuestionInputSerializer(data=request.data)
    if not serializer.is_valid():
        logger.warning("Invalid space question; fields: %s", sorted(serializer.errors))
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    data = serializer.validated_data
    current = modes.current_mode(request.user, couple)
    if current not in (None, "mixed", data["mode"]):
        return Response({"mode": ["Add prompts to the mode you're playing."]}, status=status.HTTP_400_BAD_REQUEST)
    kind = ""
    if data["mode"] == TRUTH_OR_DARE:
        kind = data.get("kind") or classify(data["text"])
    # The author picks the level; by default, the level the couple plays at.
    level = data.get("level") or comfort.couple_level(couple.pk)
    if couple.kind == FRIENDS:  # A friends space plays at Sweet, its own questions too.
        level = SWEET
    question = CustomQuestion.objects.create(
        space=couple, text=data["text"], mode=data["mode"], kind=kind, author=request.user, level=level
    )
    # Server-authoritative rooms get it too, so both partners see it once.
    add_custom_card(question)
    return Response(
        {"text": question.text, "mode": question.mode, "is_custom": True},
        status=status.HTTP_201_CREATED,
    )


def landing_page(request):
    # Signed-in people belong on their space page: it shows their couple,
    # or how to start or join one.
    if request.user.is_authenticated:
        return redirect("/space/")
    return render(request, "game/landing.html")


def old_space_page(page):
    """An address from before spaces had their own (/modes/, /play/…):
    on to the same page of the open space opened last, or the spaces hub."""

    @login_required
    def view(request):
        space = landing_space(request.user)
        if space is None:
            return redirect("/spaces/")
        query = request.META.get("QUERY_STRING", "")
        return redirect(space_url(space, page) + (f"?{query}" if query else ""))

    return view


@space_member_required
@ensure_csrf_cookie  # The mode API needs the CSRF token for POSTs.
def mode_select_page(request):
    return render(request, "game/mode_select.html", modes.page_context(request.user, request.space))


class SpaceActionThrottle(ClientRateThrottle):
    scope = "space_action"  # The same limit as the space page's forms.


@space_member_required
@require_http_methods(["GET", "POST"])
def answers_page(request):
    """Saved answers (play.history): the couple's revealed Questions cards,
    newest first; either partner deletes one, or all, for both."""
    if request.method == "POST":
        if not SpaceActionThrottle().allow_request(request, None):
            return HttpResponse("Too many attempts. Please wait a minute and try again.", status=429)
        action = request.POST.get("action")
        if action == "delete":
            record = request.POST.get("record", "")
            if record.isdigit() and history.delete_record(request.user, request.space, int(record)):
                messages.success(request, "Deleted for both of you.")
        elif action == "delete_all":
            if request.POST.get("confirm") != "yes":
                messages.error(request, "Tick the box to confirm that you want to delete every saved card.")
            else:
                count = history.delete_all(request.user, request.space)
                messages.success(request, f"Deleted {count} saved card{'s' if count != 1 else ''} for both of you.")
        return redirect(space_url(request.space, "answers/"))
    cards, hidden = history.records_for(request.user, request.space)
    page = Paginator(cards, history.PAGE_SIZE).get_page(request.GET.get("page"))
    response = render(request, "game/answers.html", {"page": page, "hidden": hidden, "total": len(cards)})
    response["Cache-Control"] = "no-store"  # Never kept by the browser.
    return response


@space_member_required
@ensure_csrf_cookie  # The custom-question and mode APIs need the CSRF token.
def play_page(request):
    """The couple's current mode. With none set yet, the mode opened starts
    for both; another mode's link shows the current one (switching is a
    request the partner accepts, from the mode menu)."""
    mode = request.GET.get("mode")
    if mode not in modes.MODE_GAMES:
        return redirect(space_url(request.space, "modes/"))
    current = modes.current_mode(request.user, request.space)
    if current is None:
        try:
            current = modes.start(request.user, request.space, mode)["mode"]
        except modes.Invalid:  # Spicy Only, below Spicy: its tile explains.
            return redirect(space_url(request.space, "modes/"))
    if current != mode:
        return redirect(space_url(request.space, f"play/?mode={current}"))
    # Opening the game shows what these said (who answered, what's playing).
    for kind in (notifications.ANSWERED, notifications.REVEALED, *notifications.TURN_KINDS,
                 notifications.MODE_SWITCHED):
        notifications.mark_read(request.user, kind=kind, couple_id=request.space.pk, mode=mode)
    game = modes.MODE_GAMES[mode]
    # A Race / Team up game's "How to play", for each style (play.games.play_style).
    rules = getattr(get_game(game), "rules", None)
    return render(request, "game/play.html", {**modes.page_context(request.user, request.space),
                                              "game": game, "style_rules": rules})


@require_GET
def favicon(request):
    """Browsers ask the site root for /favicon.ico: send them to the icon
    (a temporary redirect, since its static URL changes with each version)."""
    return redirect(static("icons/favicon.ico"))


@require_GET
@cache_control(no_cache=True)
def service_worker(request):
    """static/service-worker.js, served from the root so its scope is the
    whole site. Browsers re-check it on every visit (no-cache)."""
    with open(finders.find("service-worker.js"), encoding="utf-8") as source:
        return HttpResponse(source.read(), content_type="application/javascript")


@require_GET
def offline_page(request):
    """What the service worker shows when a page can't load. Never personal."""
    return render(request, "game/offline.html")
