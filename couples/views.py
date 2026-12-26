import logging
import re

from django.contrib import messages
from django.db import DatabaseError
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from accounts.views import rate_limited
from insights import sources as insight_sources
from notifications import services as notifications
from play import comfort, daily, history, modes, taste
from play.tree import tree

from . import services, starter
from .access import landing_space, open_memberships, space_member_required, space_url
from .models import COUPLE, FRIENDS
from .notices import closure_notice_for, closure_seen, send_closure_notices

logger = logging.getLogger(__name__)

# The token from an invitation link waits here until the person accepts. It
# never goes back into a URL or a page.
PENDING_INVITE = "pending_invite"
NEW_INVITE_URL = "new_invite_url"
# The space just joined from a dare: its next page is "It sprouted".
SPROUTED = "sprouted"


# Real tokens are 43 characters; anything far longer is not kept.
MAX_TOKEN_LENGTH = 100
TOKEN_SHAPE = re.compile(r"[A-Za-z0-9_-]{20,%d}" % MAX_TOKEN_LENGTH)


def token_from_link(text):
    """The token from a pasted invitation link (".../invite/#<token>") or a
    pasted bare token; None if it can't be one."""
    text = (text or "").strip()
    if "#" in text:
        text = text.split("#", 1)[1].strip()
    return text if TOKEN_SHAPE.fullmatch(text) else None


@ensure_csrf_cookie
@rate_limited("invite_link")
@require_http_methods(["GET", "POST"])
def invitation_page(request):
    """Invitation links look like /invite/#<token>. Browsers never send the
    part after "#", so the token stays out of server and proxy logs; this
    page reads it and posts it back."""
    if request.method == "GET":
        return render(request, "couples/invite.html")
    if "link" in request.POST:
        # Pasted on this page (e.g. from "Have an invite?" on sign-in).
        token = token_from_link(request.POST["link"])
        if token is None:
            messages.error(request, services.InvalidInvitation.message)
            return redirect("/invite/")
    else:
        token = request.POST.get("token", "")
    if token and len(token) <= MAX_TOKEN_LENGTH:
        request.session[PENDING_INVITE] = token
    if not request.user.is_authenticated:
        return redirect("/invite/welcome/")
    return redirect("/space/")


@require_http_methods(["GET"])
def invitation_welcome(request):
    """Who invited you, for someone who hasn't signed in: opening a link used
    to land on a bare sign-in form. Create an account comes first, since
    most people with a link are new."""
    if request.user.is_authenticated or not request.session.get(PENDING_INVITE):
        return redirect("/space/" if request.user.is_authenticated else "/invite/")
    try:
        token = request.session[PENDING_INVITE]
        inviter, kind = services.invitation_preview(token)
        picks = starter.of_invitation(token)
    except services.InvitationError as error:
        request.session.pop(PENDING_INVITE, None)
        return render(request, "couples/invited.html", {"error": str(error)})
    # "Your partner" / "Your friend" when they haven't chosen a name yet.
    page = {"inviter": inviter, "friends": kind == FRIENDS}
    if picks:  # They made it a dare: guess first, sign up after.
        guess = starter.guess_for(request.session, token)
        page |= {"dare": True, "questions": starter.questions(), "result": starter.result(picks, guess) if guess else None}
    return render(request, "couples/invited.html", page)


@rate_limited("invite_link")
@require_http_methods(["POST"])
def invitation_guess(request):
    """A guess at the inviter's three picks, before any account. One go: it
    waits in this visit, and is saved only if they join."""
    token = request.session.get(PENDING_INVITE)
    letters = starter.from_form(request.POST)
    if token and letters and starter.guess_for(request.session, token) is None:
        starter.keep_guess(request.session, token, letters)
    return redirect("/invite/welcome/")


@rate_limited("invite_link")
@require_http_methods(["GET", "POST"])
def start_page(request):
    """/start/: who's going to guess, then three quick picks, then sign up.
    The picks wait in this visit until there's an account to keep them."""
    if request.user.is_authenticated:
        return redirect("/space/")
    if request.method == "POST":
        letters = starter.from_form(request.POST)
        kind = FRIENDS if request.POST.get("who") == FRIENDS else COUPLE
        if letters is None:
            return redirect("/start/")
        starter.keep_made(request.session, kind, letters)
        source = insight_sources.normalize(request.POST["from"]) if request.POST.get("from") else None
        return redirect("/accounts/register/" + (f"?from={source}" if source else ""))
    return render(request, "couples/start.html", {"questions": starter.questions()})


def begin_from_picks(request):
    """Someone who made their picks has just signed up: their space, their
    picks and a link to send, ready. The page to go to, or None."""
    made = starter.made(request.session)
    if made is None or request.session.get(PENDING_INVITE):
        return None
    try:
        space = _new_space(request, made[0])
    except services.InvitationError:
        return None
    return space_url(space, "welcome/")


def _new_space(request, kind):
    """A space with its invitation link ready to send, one tap less; and the
    three picks made on the way here, if any."""
    created = services.create_space(request.user, kind)
    made = starter.made(request.session)
    if made and made[0] == kind:
        starter.save_picks(request.user, created, made[1])
        request.session.pop(starter.MADE, None)
    _new_invite(request, created)
    return created


# What can be done without a space: start one, or join one.
SPACELESS_ACTIONS = {"create_couple", "create_friends", "accept_invite", "use_invite_link", "dismiss_invite",
                      "closure_seen"}


@login_required
@rate_limited("space_action")
@require_http_methods(["GET", "POST"])
def space(request):
    """/space/ (where sign-in and invitation links lead): on to the open
    space opened last, else the spaces hub. Its old forms still work."""
    if request.method == "POST":
        return _spaceless_post(request)
    landing = landing_space(request.user)
    return redirect(space_url(landing) if landing else "/spaces/")


@login_required
@rate_limited("space_action")
@require_http_methods(["GET", "POST"])
def spaces_hub(request):
    """/spaces/: every open space this person is in, each linking to its
    own address; starting a couple space (if they have none) or joining one."""
    if request.method == "POST":
        return _spaceless_post(request)
    memberships = list(open_memberships(request.user))
    return render(request, "couples/hub.html", {
        "spaces": [{"url": space_url(m.couple), "title": _space_title(request.user, m),
                    "unread": notifications.unread_count(request.user, m.couple)} for m in memberships],
        "can_start_couple": not any(m.space_kind == COUPLE for m in memberships),
        "can_start_friends": sum(m.space_kind == FRIENDS for m in memberships) < services.MAX_FRIENDS_SPACES,
        "invite": _pending_invite(request),
        "closure_notice": closure_notice_for(request.user),
    })


def _partner_name(user, couple):
    partner = services.partner_in(user, couple)
    return partner.name_in(couple) if partner else None


def _space_title(user, membership):
    partner = services.partner_in(user, membership.couple)
    if membership.space_kind == FRIENDS:
        return f"Friends space with {partner.name_in(membership.couple)}" if partner else "Friends space (invite your friend)"
    return f"Couple space with {partner.name_in(membership.couple)}" if partner else "Couple space (invite your partner)"


def _spaceless_post(request):
    """Starting or joining a space, from the hub (or an old /space/ form)."""
    if request.POST.get("action") not in SPACELESS_ACTIONS:
        messages.error(request, "Open your space to do that.")
        return redirect("/spaces/")
    joined = _handle_action(request, None)
    return redirect(_home_of(request, joined) if joined else "/spaces/")


def _home_of(request, space):
    """A space's own page; or, right after joining from a dare, "It sprouted"."""
    if request.session.pop(SPROUTED, None) == str(space.pk):
        return space_url(space, "three/?joined=1")
    return space_url(space)


@space_member_required
@ensure_csrf_cookie
@require_http_methods(["GET"])
def welcome_page(request):
    """/s/<id>/welcome/: right after signing up from the three picks. Your
    seed, the dare to send, and putting it on your phone. Only while there's
    nobody else yet."""
    space = request.space
    if services.partner_in(request.user, space):
        return redirect(space_url(space))
    return render(request, "couples/welcome.html", {
        "new_invite_url": request.session.pop(NEW_INVITE_URL, None),
        "pending_invitation": services.pending_invitation(request.user, space),
        "dare": starter.state(request.user, space)["mine"] is not None,
    })


@space_member_required
@require_http_methods(["GET"])
def here_yet(request):
    """/api/s/<id>/here/: whether the other person has joined, for the pages
    that wait for them (static/js/waiting.js)."""
    return JsonResponse({"here": services.partner_in(request.user, request.space) is not None})


@space_member_required
@rate_limited("space_action")
@require_http_methods(["GET", "POST"])
def three_page(request):
    """/s/<id>/three/: three quick picks, yours and theirs."""
    user, space = request.user, request.space
    here = space_url(space, "three/")
    if request.method == "POST":
        letters = starter.from_form(request.POST)
        if letters is None:
            messages.error(request, "Tap one for each of the three.")
        elif request.POST.get("action") == "guess":
            starter.save_guess(user, space, letters)
        else:
            starter.save_picks(user, space, letters)
        return redirect(here)
    partner_name = _partner_name(user, space)
    return render(request, "couples/three.html", {
        "questions": starter.questions(), "three": starter.state(user, space),
        "partner_name": partner_name, "joined": bool(partner_name) and request.GET.get("joined") == "1",
    })


@space_member_required
@ensure_csrf_cookie  # The mode API needs the CSRF token for POSTs.
@rate_limited("space_action")
@require_http_methods(["GET", "POST"])
def space_page(request):
    """/s/<id>/: one space, games first (owner, 2026-12-26): what's waiting for
    you, then every game. Its forms act on this space only."""
    user, couple = request.user, request.space
    if request.method == "POST":
        return _act(request, couple)
    context = _space_context(request)
    partner, three = context["partner"], context["three"]
    return render(request, "couples/space.html", {
        **context,
        **modes.menu(user, couple),
        # Until it's played through, and the week after a guess comes in.
        "three_news": bool(partner) and (
            bool(three["mine"] or three["theirs"]) and three["todo"] is not None
            or bool(three["mine"] and three["mine"].guessed_at and not three["mine"].guess_is_old)),
        "pending_invitation": services.pending_invitation(user, couple),
        # Shown once, right after it was created.
        "new_invite_url": request.session.pop(NEW_INVITE_URL, None),
        "invite": _pending_invite(request),
    })


@space_member_required
@rate_limited("space_action")
@require_http_methods(["GET", "POST"])
def us_page(request):
    """/s/<id>/us/: the two of you: the tree, moments, settings and the rest
    that isn't a game."""
    if request.method == "POST":
        return _act(request, request.space, stay="us/")
    return render(request, "couples/us.html", _space_context(request))


def _act(request, couple, stay=""):
    """A form on this space's pages, and where it leaves the person."""
    now_in = _handle_action(request, couple)
    if now_in is None:  # Closed: it's gone for both.
        return redirect("/spaces/")
    settings_page = space_url(couple, "settings/")
    # The same forms on this space's Settings page come back there; nothing else.
    if now_in == couple and request.POST.get("next") == settings_page:
        return redirect(settings_page)
    if now_in == couple and stay:
        return redirect(space_url(couple, stay))
    return redirect(_home_of(request, now_in))


def _space_context(request):
    """What Games and Us both show: the two of you, the tree, today's
    question, the bell, and whether something on Us wants a look."""
    user, couple = request.user, request.space
    partner = services.partner_in(user, couple)
    notifications.mark_read(user, kind=notifications.THOUGHT, couple_id=couple.pk)
    state = modes.page_context(user, couple)
    closed = closure_notice_for(user)
    # Only while it plays Sweet: at Spicy, questions not reviewed yet play anyway.
    to_review = len(comfort.reviewable_questions(user, couple)) if state["mode_state"]["level"] == "sweet" else 0
    ask_taste = bool(partner) and request.membership.comfort_picked and not taste.mine(request.membership)["answered"]
    return {
        "today": daily.glance(user, couple) if partner else None,
        "tree": tree(daily.rhythm(couple)["days_connected"] if partner else 0),
        "membership": request.membership,
        "partner": partner,
        "partner_name": _partner_name(user, couple),
        "three": starter.state(user, couple),
        # (The unread count comes from notifications.context_processors.)
        "notification_items": notifications.recent(user, couple),
        "closure_notice": closed,
        "review_count": to_review,
        "ask_taste": ask_taste,
        "us_news": bool(closed or to_review or ask_taste or not user.display_name),
        **state,
    }


def _new_invite(request, couple):
    """Make this space's invitation link; the space page shows it once."""
    token = services.create_invitation(request.user, couple)
    request.session[NEW_INVITE_URL] = request.build_absolute_uri(f"/invite/#{token}")


def _pending_invite(request):
    """What the waiting invitation would do, checked afresh on every view:
    {"state": JOIN | ALREADY_MEMBER | SWITCH, "inviter": name, "kind": the space's}, or
    {"error": message} once (the dead invitation is then forgotten)."""
    token = request.session.get(PENDING_INVITE)
    if not token:
        return None
    try:
        state, inviter, kind = services.invitation_for(request.user, token)
    except services.InvitationError as error:
        request.session.pop(PENDING_INVITE, None)
        return {"error": str(error)}
    mine = services._couple_space(request.user) if state == services.SWITCH else None
    # A couple space with nobody else in it: joining costs nobody anything.
    return {"state": state, "inviter": inviter, "kind": kind,
            "alone": bool(mine) and services.partner_in(request.user, mine.couple) is None}


def _accept_invite(request):
    """The space joined, or None."""
    user = request.user
    token = request.session.get(PENDING_INVITE)
    if not token:
        messages.error(request, "Open the invitation link again to join.")
        return None
    couple_space = services._couple_space(user)  # The only kind a join can close.
    previous = couple_space.couple if couple_space else None
    # Both started on their own: the three they picked come along.
    waiting_alone = previous is not None and services.partner_in(user, previous) is None
    own_picks = starter.state(user, previous)["mine"] if waiting_alone else None
    try:
        joined = services.redeem_invitation(user, token, switch=request.POST.get("confirm_switch") == "yes")
    except services.SwitchNeedsConfirmation as error:
        messages.error(request, str(error))  # The invitation stays, ready to confirm.
        return None
    except services.AlreadyMember as error:
        request.session.pop(PENDING_INVITE, None)
        messages.info(request, str(error))
        return None
    except services.InvitationError:
        request.session.pop(PENDING_INVITE, None)
        raise
    except DatabaseError:
        logger.exception("Accepting an invitation failed.")
        messages.error(request, "Something went wrong while joining. Nothing has changed: "
                                "you're still in the same space as before. Please try again.")
        return None
    guess = starter.guess_for(request.session, token)
    if guess:
        starter.save_guess(user, joined, guess)
    for waiting in (PENDING_INVITE, starter.GUESSED, starter.MADE):
        request.session.pop(waiting, None)
    if own_picks and joined.kind == COUPLE:
        starter.save_picks(user, joined, own_picks.picks)
    if starter.state(user, joined)["theirs"]:
        request.session[SPROUTED] = str(joined.pk)
    # Whoever sent the invitation hears that it worked.
    notifications.notify_partner(user, joined.pk, notifications.JOINED)
    if previous is not None:
        previous.refresh_from_db()
    if waiting_alone and previous.closed_at is not None:
        messages.success(request, "You've joined your partner's couple space.")
    elif previous is not None and previous.closed_at is not None:
        send_closure_notices(request, previous)
        messages.success(request, "Your previous space is closed, and you've joined your partner's couple space.")
    elif joined.kind == FRIENDS:
        messages.success(request, "You've joined your friend's space.")
    else:
        messages.success(request, "You've joined your partner's couple space.")
    return joined


def _handle_action(request, couple):
    """Do the posted action, for this space (None: no space, only the
    SPACELESS_ACTIONS). Returns the space the person is now in: a new or
    joined one, else this one; None once it has closed."""
    user, action = request.user, request.POST.get("action")
    try:
        if action == "create_couple":
            created = _new_space(request, COUPLE)
            messages.success(request, "Your couple space is ready. Invite your partner.")
            return created
        if action == "create_friends":
            created = _new_space(request, FRIENDS)
            messages.success(request, "Your friends space is ready. Invite your friend.")
            return created
        if couple is None and action not in SPACELESS_ACTIONS:
            return None
        elif action == "create_invite":
            _new_invite(request, couple)
        elif action == "revoke_invites":
            services.revoke_invitations(user, couple)
            messages.success(request, "The invitation link no longer works.")
        elif action == "accept_invite":
            return _accept_invite(request) or couple
        elif action == "use_invite_link":
            token = token_from_link(request.POST.get("invite_link"))
            if token is None:
                messages.error(request, services.InvalidInvitation.message)
            else:
                request.session[PENDING_INVITE] = token
        elif action == "dismiss_invite":
            request.session.pop(PENDING_INVITE, None)
        elif action == "closure_seen":
            closure_seen(user, request.POST.get("space"))
        elif action == "review_questions":
            choices = {}
            for name, value in request.POST.items():
                pk = name.removeprefix("level-")
                if name.startswith("level-") and pk.isdigit():
                    choices[int(pk)] = value
            saved = comfort.review_questions(user, couple, choices)
            messages.success(request, f"Saved {saved} question{'s' if saved != 1 else ''}.")
        elif action == "thought":
            if notifications.notify_partner(user, couple.pk, notifications.THOUGHT):
                messages.success(request, "Sent.")
            else:
                messages.success(request, "Your last one is still waiting for them. That's enough for now.")
        elif action in ("save_answers_on", "save_answers_off"):
            history.set_saving(user, couple, action == "save_answers_on")
            messages.success(request, "Saved.")
        elif action in ("daily_in_quiz_on", "daily_in_quiz_off"):
            from play import who_knows_daily

            who_knows_daily.set_choice(user, couple, action == "daily_in_quiz_on")
            messages.success(request, "Saved.")
        elif action == "set_day_zone":
            from accounts import time_zones

            try:
                time_zones.set_space(couple, request.POST.get("zone"), by=user)
                messages.success(request, "Saved.")
            except time_zones.ZoneError as error:
                messages.error(request, str(error))
        elif action == "set_comfort":
            level = comfort.set_level(user, couple, request.POST.get("level"))
            # The first pick: the same words whatever either of them picked.
            messages.success(request, "Saved. You can change it any time in Settings." if request.POST.get("first")
                             else f"Saved. You're playing at {modes.LEVEL_LABELS[level]}.")
        elif action == "set_explicit":
            # "Saved." only: never whether the space now gets them.
            comfort.set_explicit(user, couple, request.POST.get("explicit") == "on")
            messages.success(request, "Saved.")
        elif action == "leave_couple":
            if request.POST.get("confirm") != "yes":
                messages.error(request, "Tick the box to confirm that you want to close this space.")
            else:
                closed = services.close_couple(user, couple)
                send_closure_notices(request, closed)
                messages.success(request, f"You left. The {closed.noun} is closed for both of you.")
                return None
    except (services.InvitationError, comfort.LevelError) as error:
        messages.error(request, str(error))
    return couple
