"""Which space a request acts on (owner, 2026-11-27).

A person may be in several spaces, so nothing ever guesses "the user's
space": every service is told the space, and checks the user is an active
member of it. `membership_in` is that check.

`only_space` is temporary (spaces checkpoints 2 and 3): the person's one
active space, for the entry points that don't name a space yet. Checkpoint 3
gives every page, API and WebSocket its space in the address and deletes it.
"""

from .models import Membership


def membership_in(user, couple):
    """This user's active membership of this space (an object or its id), or
    None: not signed in, not a member, left, or no such space."""
    if couple is None or not getattr(user, "is_authenticated", False):
        return None
    couple_id = getattr(couple, "pk", couple)
    return Membership.objects.active().select_related("couple").filter(user=user, couple_id=couple_id).first()


def only_space(user):
    """TEMPORARY, deleted in spaces checkpoint 3: the user's one active
    space's membership, or None."""
    if not getattr(user, "is_authenticated", False):
        return None
    return Membership.objects.active().select_related("couple").filter(user=user).first()
