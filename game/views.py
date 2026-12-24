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
from play import comfort, history, howto, modes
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
    return render(request, "game/mode_select.html", {**modes.page_context(request.user, request.space),
                                                     "games": modes.menu(request.user, request.space)})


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
    current = mode if mode in modes.OWN_PACE else modes.current_mode(request.user, request.space)
    if current is None:
        try:
            current = modes.start(request.user, request.space, mode)["mode"]
        except modes.Invalid:  # Spicy Only, below Spicy: its tile explains.
            return redirect(space_url(request.space, "modes/"))
    if current != mode:
        return redirect(space_url(request.space, f"play/?mode={current}"))
    # Opening the game shows what these said (who answered, what's playing).
    for kind in (notifications.ANSWERED, notifications.REVEALED, notifications.YOUR_TURN, notifications.GAME_OVER, *notifications.TURN_KINDS,
                 notifications.MODE_SWITCHED):
        notifications.mark_read(request.user, kind=kind, couple_id=request.space.pk, mode=mode)
    game = modes.MODE_GAMES[mode]
    if mode in modes.OWN_PACE:  # A lighter page of their own; the space's current mode stays as it is.
        return render(request, "game/own_pace.html", {
            **modes.page_context(request.user, request.space), "game": game, "game_mode": mode, "game_name": modes.LABELS[mode],
            "how_steps": howto.STEPS[mode], "rules": get_game(game).rules})
    # A Race / Team up game's "How to play", for each style (play.games.play_style).
    rules = getattr(get_game(game), "rules", None)
    # Spicy Only, while explicit questions are off for this couple space: one
    # neutral line, the same for both, saying only where the setting is.
    setting_line = (comfort.EXPLICIT_OFF_LINE if mode == "spicy" and request.space.kind != FRIENDS
                    and not comfort.explicit_on(request.space.pk) else "")
    return render(request, "game/play.html", {**modes.page_context(request.user, request.space),
                                              "game": game, "how_steps": howto.STEPS[mode], "style_rules": rules, "setting_line": setting_line})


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


# The Daily Question (play.daily).

class SpaceDailyRateThrottle(UserRateThrottle):
    scope = "space_daily"


def _daily_date(value):
    import datetime

    try:
        return datetime.date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _daily_error(error):
    return Response({"detail": str(error)}, status=error.status)


def _no_store(response):
    response["Cache-Control"] = "no-store"  # Answers are never kept by the browser.
    return response


@api_view(["GET"])
@permission_classes([IsAuthenticated])
@throttle_classes([SpaceDailyRateThrottle])
def space_daily(request, space_id):
    """The Daily Question as this member may see it (not a member: 404)."""
    from play import daily

    couple = space_for(request.user, space_id).couple
    try:
        return _no_store(Response(daily.page_for(request.user, couple)))
    except daily.DailyError as error:
        return _daily_error(error)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([SpaceDailyRateThrottle])
def space_daily_action(request, space_id, action):
    """POST {"date", "text"} to answer/, or {"date", "emoji"} to react/."""
    from chat.crypto import ChatKeyMissing
    from play import daily

    couple = space_for(request.user, space_id).couple
    date = _daily_date(request.data.get("date"))
    if date is None:
        return Response({"detail": "Send the day's date."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        if action == "answer":
            shown = daily.answer(request.user, couple, date, request.data.get("text"))
        elif action == "swap":
            shown = daily.swap(request.user, couple, date)
        else:
            shown = daily.react(request.user, couple, date, request.data.get("emoji"))
    except daily.DailyError as error:
        return _daily_error(error)
    except ChatKeyMissing:
        return Response({"detail": "The Daily Question isn't set up on this server yet."},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return _no_store(Response(shown))


@space_member_required
@require_http_methods(["GET", "POST"])
def daily_page(request):
    """The Daily Question page. Its forms answer and react, then come back."""
    from chat.crypto import ChatKeyMissing
    from play import daily, days

    couple = request.space
    if request.method == "POST":
        if not SpaceActionThrottle().allow_request(request, None):
            return HttpResponse("Too many attempts. Please wait a minute and try again.", status=429)
        date, action = _daily_date(request.POST.get("date")), request.POST.get("action")
        try:
            if date is None or action not in ("answer", "react", "swap"):
                raise daily.Invalid("Something went wrong. Please try again.")
            if action == "answer":
                daily.answer(request.user, couple, date, request.POST.get("text"))
            elif action == "swap":
                daily.swap(request.user, couple, date)
            else:
                daily.react(request.user, couple, date, request.POST.get("emoji"))
        except daily.NotMember:
            raise Http404() from None
        except daily.DailyError as error:
            messages.error(request, str(error))
        except ChatKeyMissing:
            messages.error(request, "The Daily Question isn't set up on this server yet.")
        return redirect(space_url(couple, "daily/"))
    for kind in notifications.DAILY_KINDS:  # Opening it shows what these said.
        notifications.mark_read(request.user, kind=kind, couple_id=couple.pk)
    shown = daily.page_for(request.user, couple)
    partner = shown["partner"]
    response = render(request, "game/daily.html", {
        **shown,
        # In a sentence: "Ben", or "your partner" / "your friend".
        "partner_in_sentence": (partner if partner and not partner.startswith("Your ")
                                else f"your {couple.other_word}"),
        "reactions": daily.REACTIONS,
        "day_zone_label": days.zone_label(days.space_zone(couple)),
    })
    return _no_store(response)


@space_member_required
@require_http_methods(["GET", "POST"])
def moments_page(request):
    """Moments (play.moments): wins, thank-yous and dates. Its forms act on
    this space, then come back."""
    from chat.crypto import ChatKeyMissing
    from play import moments, notes

    user, couple = request.user, request.space
    if request.method == "POST":
        if not SpaceActionThrottle().allow_request(request, None):
            return HttpResponse("Too many attempts. Please wait a minute and try again.", status=429)
        action, item = request.POST.get("action"), request.POST.get("id", "")
        try:
            if action in ("win", "thanks"):
                try:
                    notes.send(user, couple, action, request.POST.get("text"), request.FILES.get("photo"))
                except notes.NoteError as error:  # What they wrote stays on the page.
                    messages.error(request, str(error))
                    return _moments(request, open_form=action, draft=request.POST.get("text", ""), status=400)
                messages.success(request, "Sent.")
            elif action == "reply" and item.isdigit():
                notes.reply(user, couple, int(item), request.POST.get("quick") or request.POST.get("text"))
            elif action == "delete_note" and item.isdigit():
                notes.delete(user, couple, int(item))
                messages.success(request, "Deleted for both of you.")
            elif action == "add_date":
                moments.add_date(user, couple, request.POST.get("name"), request.POST.get("date"),
                                 request.POST.get("yearly"))
            elif action == "remove_date" and item.isdigit():
                moments.remove_date(user, couple, int(item))
        except (notes.NoteError, moments.MomentError) as error:
            messages.error(request, str(error))
        except ChatKeyMissing:
            messages.error(request, "Moments isn't set up on this server yet.")
        return redirect(space_url(couple, "moments/"))
    for kind in notifications.NOTE_KINDS:  # Opening it shows what these said.
        notifications.mark_read(user, kind=kind, couple_id=couple.pk)
    return _moments(request, open_form=request.GET.get("write", ""))


def _moments(request, open_form, draft="", status=200):
    from couples.services import partner_in
    from play import moments

    user, couple = request.user, request.space

    partner = partner_in(user, couple)
    return _no_store(render(request, "game/moments.html", {
        **moments.page_for(user, couple), "partner_name": partner.name_in(couple) if partner else None,
        "open_form": open_form, "draft": draft,
    }, status=status))


@require_GET
@space_member_required
def moment_photo(request, note_id):
    """A note's picture, for the two members only (play.photos). Never kept
    by the browser, and never anything but a JPEG."""
    from play import photos

    data = photos.read(request.space, note_id)
    if data is None:
        raise Http404
    response = HttpResponse(data, content_type="image/jpeg")
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'"
    response["Cross-Origin-Resource-Policy"] = "same-origin"
    return _no_store(response)


@space_member_required
@require_http_methods(["GET", "POST"])
def topics_page(request):
    """This member's own stage and topics (play.taste). Private: the page
    never shows what the other member chose, or that they did."""
    from play import taste

    couple = request.space
    if request.method == "POST":
        if not SpaceActionThrottle().allow_request(request, None):
            return HttpResponse("Too many attempts. Please wait a minute and try again.", status=429)
        taste.save(request.user, couple, request.POST.get("stage", ""),
                   {key: request.POST.get(f"topic-{key}", "") for key, _ in taste.topics_for(couple)})
        messages.success(request, "Saved. Your questions will follow it.")
        return redirect(space_url(couple))
    mine = taste.mine(request.membership)
    return _no_store(render(request, "game/topics.html", {
        "stages": [(value, label, value == mine["stage"]) for value, label in taste.STAGES.items()],
        "topics": [(key, label, "more" if key in mine["more"] else "less" if key in mine["less"] else "")
                   for key, label in taste.topics_for(couple)],
    }))
