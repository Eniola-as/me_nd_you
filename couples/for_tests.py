"""For tests only: which spaces someone is in. The app never asks this
(couples.access: every request names its space); tests use it to check
where an action left someone."""

from .models import Membership


def spaces_of(user):
    """The spaces this user is an active member of, oldest first."""
    return [m.couple for m in Membership.objects.active().filter(user=user).select_related("couple").order_by("pk")]


def the_space(user):
    """The one space this user is in, or None; fails if there are more."""
    spaces = spaces_of(user)
    assert len(spaces) <= 1, f"{user} is in {len(spaces)} spaces"
    return spaces[0] if spaces else None


def page_of(user, old):
    """A page address from before spaces had their own ("/space/",
    "/modes/", "/play/?mode=truth", "/settings/#review") as the same page
    of this user's one space ("/s/<id>/…")."""
    space = the_space(user)
    assert space is not None, f"{user} has no space"
    page = old.removeprefix("/").removeprefix("space/")
    return f"/s/{space.pk}/{page}"


def both_pick(couple, level="spicy"):
    """Both have answered "How do you want to play?" (play.comfort)."""
    couple.memberships.update(comfort=level, comfort_picked=True)
