import logging
import re

from django.contrib import messages
from django.db import DatabaseError
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from accounts.views import rate_limited
from notifications import services as notifications
from game.levels import suggest
from play import comfort, daily, history, modes, taste
from play.tree import tree

from . import services
from .access import landing_space, open_memberships, space_member_required, space_url
from .models import COUPLE, FRIENDS
from .notices import closure_notice_for, send_closure_notices

logger = logging.getLogger(__name__)

# The token from an invitation link waits here until the person accepts. It
# never goes back into a URL or a page.
PENDING_INVITE = "pending_invite"
NEW_INVITE_URL = "new_invite_url"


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
        inviter, kind = services.invitation_preview(request.session[PENDING_INVITE])
    except services.InvitationError as error:
        request.session.pop(PENDING_INVITE, None)
        return render(request, "couples/invited.html", {"error": str(error)})
    # "Your partner" / "Your friend" when they haven't chosen a name yet.
    return render(request, "couples/invited.html", {"inviter": inviter, "friends": kind == FRIENDS})


# What can be done without a space: start one, or join one.
SPACELESS_ACTIONS = {"create_couple", "create_friends", "accept_invite", "use_invite_link", "dismiss_invite"}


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
    return redirect(space_url(joined) if joined else "/spaces/")


@space_member_required
@rate_limited("space_action")
@require_http_methods(["GET", "POST"])
def space_page(request):
    """/s/<id>/: one space. Its forms act on this space only."""
    couple = request.space
    if request.method == "POST":
        now_in = _handle_action(request, couple)
        if now_in is None:  # Closed: it's gone for both.
            return redirect("/spaces/")
        settings_page = space_url(couple, "settings/")
        # The same forms on this space's Settings page come back there; nothing else.
        if now_in == couple and request.POST.get("next") == settings_page:
            return redirect(settings_page)
        return redirect(space_url(now_in))

    user = request.user
    partner = services.partner_in(user, couple)
    notifications.mark_read(user, kind=notifications.THOUGHT, couple_id=couple.pk)
    return render(request, "couples/space.html", {
        "today": daily.glance(user, couple) if partner else None,
        "tree": tree(daily.rhythm(couple)["days_connected"]) if partner else None,
        "own_pace_turns": [game for game in modes.own_pace(user, couple) if game["your_turn"]],
        "membership": request.membership,
        "partner": partner,
        "partner_name": _partner_name(user, couple),
        "pending_invitation": services.pending_invitation(user, couple),
        # Shown once, right after it was created.
        "new_invite_url": request.session.pop(NEW_INVITE_URL, None),
        "invite": _pending_invite(request),
        # (The unread count comes from notifications.context_processors.)
        "notification_items": notifications.recent(user, couple),
        "closure_notice": closure_notice_for(user),
        # Custom questions from before comfort levels, with a first guess.
        "taste": taste.mine(request.membership),
        "review_questions": [(q, suggest(q.text)) for q in comfort.reviewable_questions(user, couple)],
        # "Save our answers": each partner's own choice, seen by both.
        "save_answers": history.choices(user, couple),
        **modes.page_context(user, couple),
    })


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
    return {"state": state, "inviter": inviter, "kind": kind}


def _accept_invite(request):
    """The space joined, or None."""
    user = request.user
    token = request.session.get(PENDING_INVITE)
    if not token:
        messages.error(request, "Open the invitation link again to join.")
        return None
    couple_space = services._couple_space(user)  # The only kind a join can close.
    previous = couple_space.couple if couple_space else None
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
    request.session.pop(PENDING_INVITE, None)
    # Whoever sent the invitation hears that it worked.
    notifications.notify_partner(user, joined.pk, notifications.JOINED)
    if previous is not None:
        previous.refresh_from_db()
    if previous is not None and previous.closed_at is not None:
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
            created = services.create_couple(user)
            _new_invite(request, created)  # Ready to send, one tap less.
            messages.success(request, "Your couple space is ready. Invite your partner.")
            return created
        if action == "create_friends":
            created = services.create_space(user, FRIENDS)
            _new_invite(request, created)  # Ready to send, one tap less.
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
