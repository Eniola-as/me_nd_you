"""Which space a request acts on (owner, 2026-11-27).

A person may be in several spaces, so nothing ever guesses "the user's
space": every page, API and WebSocket names its space in the address
(/s/<id>/…, /api/s/<id>/…, /ws/s/<id>/…), every service is told the space,
and each checks the user is an active member of it.

`space_for` is the one way an address becomes a space. Whether the space
doesn't exist, has closed, or belongs to other people, the answer is the
same 404, so nobody can tell which, or probe ids. `membership_in` is the
check the services make.
"""

import uuid
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.db.models import F
from django.http import Http404
from django.utils import timezone

from .models import Membership


def membership_in(user, couple):
    """This user's active membership of this space (an object or its id), or
    None: not signed in, not a member, left, or no such space."""
    if couple is None or not getattr(user, "is_authenticated", False):
        return None
    couple_id = getattr(couple, "pk", couple)
    # Drawing one page asks this up to 16 times: space_member_required leaves
    # its answer here, for that request only.
    checked = getattr(user, "_membership_for_page", None)
    if checked is not None and checked.couple_id == couple_id:
        return checked
    return Membership.objects.active().select_related("couple").filter(user=user, couple_id=couple_id).first()


def space_for(user, space_id):
    """The user's active membership of the space with this id. Otherwise
    Http404, the same for every reason."""
    try:
        space_id = uuid.UUID(str(space_id))
    except ValueError:
        raise Http404() from None
    membership = membership_in(user, space_id)
    if membership is None or membership.couple.closed_at is not None:
        raise Http404()
    return membership


def space_member_required(view):
    """For the pages under /s/<space_id>/: signed in (else sign in first,
    whatever the id), then a member of that space (else the 404). The view
    finds the space in request.space and the membership in
    request.membership."""

    @wraps(view)
    @login_required
    def wrapped(request, space_id, *args, **kwargs):
        membership = space_for(request.user, space_id)
        request.membership, request.space = membership, membership.couple
        if request.method == "GET":
            request.user._membership_for_page = membership
            # Where to land next time (landing_space).
            Membership.objects.filter(pk=membership.pk).update(last_opened_at=timezone.now())
        return view(request, *args, **kwargs)

    return wrapped


def open_memberships(user):
    """The user's active memberships of spaces that are open, the one opened
    most recently first (then the one joined first)."""
    if not getattr(user, "is_authenticated", False):
        return Membership.objects.none()
    return (Membership.objects.active().select_related("couple").filter(user=user, couple__closed_at__isnull=True)
            .order_by(F("last_opened_at").desc(nulls_last=True), "joined_at", "pk"))


def landing_space(user):
    """The open space someone opened most recently (else the one they joined
    first), or None: then the spaces hub. Only for choosing where to go,
    never for acting."""
    membership = open_memberships(user).first()
    return membership.couple if membership else None


def space_url(space, page=""):
    """A page of this space, e.g. space_url(space, "modes/")."""
    return f"/s/{getattr(space, 'pk', space)}/{page}"
