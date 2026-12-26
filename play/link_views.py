"""The pages a shared link opens (play.links), for anyone, and the calls that
make one. Nothing a visitor types here is kept or sent on: an answer stays
on their page, a guess is only checked."""

from django.contrib import messages
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.utils import timezone
from django.views.decorators.cache import cache_control
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.limits import ClientRateThrottle
from accounts.views import rate_limited
from couples.access import space_member_required
from insights.counting import bump

from . import links, pictures
from .modes import LABELS, OWN_PACE

SIDES = {
    "wave": "Say what your person would say.", "would": "Pick yours. Then see if your person picks the same.",
    "who_knows": "Pick yours. Then see if your person knows you.", "emoji": "One film, food or saying. Decode it.",
    "draw": "Somebody drew this for their person. Can you tell what it is?",
}


def _title(link):
    if link["kind"] == "game":
        return {"ayo": "Ayo, the old seed game", "truths": "Three things about me. One's a lie"}.get(link["mode"], LABELS[link["mode"]])
    if link["mode"] == "draw":
        return "What's this?"
    if link["mode"] == "emoji":
        return f"Can you decode this? {link['text']}"
    return link["text"]


def _about(link):
    if link["kind"] == "guess":
        return f"{links.TRIES} tries. Tap to guess, no account needed."
    if link["kind"] == "pick":
        return "Tap to pick yours. No account needed."
    if link["kind"] == "ask":
        return "Say what your person would say. No account needed." if link["mode"] == "wave" else "Tap to answer it first. No account needed."
    return "A game for the two of you, each on your own phone."


def _found(given):
    link = links.read(given)
    if link is None:
        raise Http404()
    return link


@ensure_csrf_cookie
@require_GET
def shared_page(request, given):
    """/q/<link>/: the question, puzzle or drawing, played right here."""
    link = links.read(given)
    if link is None:
        return render(request, "play/shared.html", {"gone": True, "side": "Games for the two of you."}, status=404)
    bump(timezone.now().date(), f"link_opens:{link['mode']}")
    if link["mode"] == "emoji" or link["kind"] == "game":  # Emoji need a picture made beforehand.
        picture = static(f"social/{link['mode']}.png")
    else:
        picture = f"/q/{given}/card.png"
    shared = link.get("shared")
    return render(request, "play/shared.html", {
        "link": {key: value for key, value in link.items() if key not in ("answer", "accepts", "shared")},
        "given": given, "game_name": LABELS[link["mode"]], "tries": links.TRIES,
        "share_title": _title(link), "share_text": _about(link), "share_picture": picture,
        "side": SIDES.get(link["mode"], "Answer it first. Then see what your person says."),
        "yours": bool(shared and request.user.is_authenticated and shared.author_id == request.user.pk),
        "until": shared and shared.created_at + links.KEPT,
    })


@require_GET
@cache_control(public=True, max_age=86400)
def shared_picture(request, given):
    """/q/<link>/card.png: what a chat shows with the link."""
    link = _found(given)
    if link["mode"] == "draw" and link["kind"] == "guess":
        made = pictures.drawn(link["strokes"], link["letters"], links.TRIES)
    elif link["mode"] == "would" and link["kind"] == "pick":
        made = pictures.either(*link["options"], "We didn't agree" if link["split"] else "Pick yours")
    elif link["mode"] == "wave" and link["kind"] == "ask":
        made = pictures.question(link["text"], "We both answered. Did we match?", f"{link['score']} of {link['of']} so far", "red")
    elif link["mode"] == "who_knows" and link["kind"] == "pick":
        made = pictures.question(link["text"], "Would your person know yours?", "Pick yours", "green")
    elif link["kind"] == "ask":
        made = pictures.question(link["text"], "What would your person say?", "Answer it first", "purple")
    else:
        return redirect(static(f"social/{link['mode']}.png"))
    return HttpResponse(made, content_type="image/png")


class GuessThrottle(ClientRateThrottle):
    scope = "shared_guess"


@require_POST
def shared_guess(request, given):
    """/q/<link>/guess/ {text}: right or not. The page counts the tries; the
    answer comes with the last one."""
    if not GuessThrottle().allow_request(request, None):
        return JsonResponse({"detail": "That's a lot of guesses. Wait a minute and try again."}, status=429)
    link = _found(given)
    if link["kind"] != "guess":
        raise Http404()
    right = links.is_right(link, request.POST.get("text", "")[:100])
    over = right or request.POST.get("last") == "1"
    return JsonResponse({"right": right, **({"answer": link["answer"]} if over else {})})


@rate_limited("space_action")
@require_POST
def take_down(request, given):
    """The person who shared a drawing removes it, for everyone."""
    link = links.read(given)
    if link and link.get("shared") and request.user.is_authenticated and links.take_down(request.user, link["shared"].code):
        messages.success(request, "Your drawing is down. The link shows nothing now.")
        return redirect("/space/")
    raise Http404()


@require_GET
def your_turn(request, mode, space_id):
    """/turn/<game>/<space>/: a nudge to the person whose turn it is. It says
    the same to everyone; only the two in the space get further."""
    if mode not in OWN_PACE:
        raise Http404()
    game = f"/s/{space_id}/play/?mode={mode}"
    if request.user.is_authenticated:
        return redirect(game)
    return render(request, "play/turn.html", {
        "game_name": LABELS[mode], "next": game, "side": f"{LABELS[mode]} is waiting for you.",
        "share_title": f"Your turn in {LABELS[mode]}", "share_text": "Your game is waiting. Tap to play.",
        "share_picture": static(f"social/{mode}.png"),
    })


@space_member_required
@require_http_methods(["POST"])
def make_link(request):
    """/api/s/<id>/share/ {mode, nudge}: a link to what you're looking at in a
    game, or a nudge for the other person, and the words to send with it."""
    if not MakeThrottle().allow_request(request, None):
        return JsonResponse({"detail": "Give it a minute, then try again."}, status=429)
    mode = request.POST.get("mode", "")
    today = timezone.now().date()
    if request.POST.get("nudge"):
        if mode not in links.NUDGES:
            return JsonResponse({"detail": "That game doesn't take turns."}, status=400)
        bump(today, f"nudges_made:{mode}")
        return JsonResponse({"url": links.turn_address(mode, request.space.pk), "text": links.NUDGES[mode],
                             "picture": static(f"social/{mode}.png"), "drawing": False})
    try:
        given, text, drawing = links.make(request.membership, mode)
    except links.NotShareable as error:
        return JsonResponse({"detail": str(error) or "This one stays between you two."}, status=400)
    bump(today, f"links_made:{mode}")
    link = links.read(given)
    fixed = link["kind"] == "game" or link["mode"] == "emoji"
    return JsonResponse({"url": links.address(given), "text": text, "drawing": drawing,
                         "picture": static(f"social/{mode}.png") if fixed else f"/q/{given}/card.png"})


class MakeThrottle(ClientRateThrottle):
    scope = "share_link"

