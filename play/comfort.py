"""The couple's comfort level in play (owner, 2026-10-28; game.levels).

Each partner sets their own level; the couple plays at the lower of the two.
The server enforces it in every mode: decks, pools and piles are built only
from cards at or below the level (play.cards.DatabaseCards), custom
questions join open games only at or below it, and Spicy Only needs Spicy.
No card above the level is sent in a page, the API or a WebSocket message.
"""

from couples.models import FRIENDS, Couple, Membership
from game.levels import RANK, SPICY, SWEET, allowed, lowest

# Modes with a minimum level. Spicy Only is locked below Spicy, with an
# explanation on its tile.
MODE_LEVELS = {"spicy": SPICY}
LOCKED_MODE_MESSAGE = "Spicy Only opens when neither of you has Keep it sweet on."
FRIENDS_LOCKED_MODE_MESSAGE = "Spicy Only is for couple spaces."
FRIENDS_LEVEL_MESSAGE = "Friends spaces always play at Sweet."
# Where a couple playing a locked mode goes when their level drops (owner,
# 2026-11-26): Questions; the locked mode keeps its progress for later.
FALLBACK_MODE = "questions"


def couple_level(couple_id):
    """The level the couple plays at: the lower of its active members'. A
    friends space always plays at Sweet (owner, 2026-11-27)."""
    if Couple.objects.filter(pk=couple_id, kind=FRIENDS).exists():
        return SWEET
    return lowest(Membership.objects.active().filter(couple_id=couple_id).values_list("comfort", flat=True))


def mode_allowed(mode, level):
    return mode not in MODE_LEVELS or MODE_LEVELS[mode] in allowed(level)


def card_allowed(card_level, level):
    """Whether a question at `card_level` may be shown at `level`. A custom
    question without a level (not reviewed yet) counts as Spicy."""
    return (card_level or SPICY) in allowed(level)


class LevelError(Exception):
    pass


def set_level(user, couple, level):
    """Change this member's own level. If the couple's level changes, every
    open game follows at once, for both partners, under the same locks as a
    game action: cards above the new level leave decks, pools and piles (one
    on screen is replaced straight away), newly allowed cards are mixed into
    the unplayed part, and Spicy Only below Spicy switches to Questions,
    keeping its progress for later. Partners are told only the level the
    couple plays at, never whose setting it is. Returns the couple's level."""
    from django.db import transaction

    from couples.access import membership_in

    if level not in RANK:
        raise LevelError("Choose Sweet or Spicy.")
    membership = membership_in(user, couple)
    if membership is None:
        raise LevelError("Join a couple first.")
    couple = membership.couple
    if couple.kind == FRIENDS:
        raise LevelError(FRIENDS_LEVEL_MESSAGE)
    with transaction.atomic():
        # Lock order everywhere: memberships, the couple's mode, then rooms.
        members = list(Membership.objects.active().select_for_update().filter(couple=couple).order_by("slot"))
        before = lowest(member.comfort for member in members)
        mine = next(member for member in members if member.user_id == user.pk)
        if mine.comfort != level:
            mine.comfort = level
            mine.save(update_fields=["comfort"])
        after = lowest(member.comfort for member in members)
        if after != before:
            _follow(couple, before, after)
    return after


def _follow(couple, before, level):
    from functools import partial

    from django.db import transaction

    from notifications import services as notifications

    from . import games, modes, services
    from .cards import DatabaseCards
    from .models import CoupleMode, GameRoom

    row = CoupleMode.objects.select_for_update().filter(couple=couple).first()
    if row is not None:
        changed = False
        if row.pending_mode and not mode_allowed(row.pending_mode, level):
            row.pending_mode, row.requested_by = "", None
            changed = True
            for member in Membership.objects.active().filter(couple=couple).select_related("user"):
                notifications.mark_read(member.user, kind=notifications.MODE_REQUESTED, couple_id=couple.pk)
        if not mode_allowed(row.mode, level):
            modes._leave(couple, row.mode)  # Its unrevealed answers go, as on any switch.
            row.mode = FALLBACK_MODE
            changed = True
        if changed:
            modes._save(row)
    for room_id in GameRoom.objects.filter(couple=couple, status=GameRoom.ACTIVE).order_by("pk").values_list(
            "pk", flat=True):
        room = GameRoom.objects.select_for_update().get(pk=room_id)
        if not mode_allowed(room.variant, level):
            continue  # Locked (Spicy Only): its progress waits as it is.
        game = games.get_game(room.game)
        cards = DatabaseCards(couple, room.variant, level=level)
        allowed_before = {card["key"] for card in DatabaseCards(couple, room.variant, level=before).all()}
        added = [card for card in cards.all() if card["key"] not in allowed_before]
        refitted = game.refit(room.state, cards, seed=games.new_seed(), added=added)
        if refitted != room.state:
            services._commit(room, refitted, kind="comfort", actor=None)
    for member in Membership.objects.active().filter(couple=couple):
        transaction.on_commit(partial(modes.notify, member.user_id, couple.pk, {
            "event": "level", "level": level, "mode": row.mode if row else None,
        }))


def reviewable_questions(user, couple):
    """Custom questions from before comfort levels that this member may
    review: their own, and those whose author isn't known (owner,
    2026-11-26). The partner's are theirs to review."""
    from django.db.models import Q

    from couples.access import membership_in
    from game.models import CustomQuestion

    membership = membership_in(user, couple)
    if membership is None:
        return CustomQuestion.objects.none()
    couple = membership.couple
    return CustomQuestion.objects.filter(
        Q(author=user) | Q(author__isnull=True), space=couple, level__isnull=True,
    ).order_by("created_at", "pk")


def review_questions(user, couple, choices):
    """Save the levels chosen for this space's reviewable questions ({pk: level}); any
    other question or level is ignored. A question now at or below the
    couple's level joins their open games. Returns how many were saved."""
    from .services import add_custom_card

    saved = 0
    for question in reviewable_questions(user, couple).filter(pk__in=list(choices)):
        level = choices[question.pk]
        if level not in RANK:
            continue
        # Only if nobody reviewed it in the meantime.
        if type(question).objects.filter(pk=question.pk, level__isnull=True).update(level=level):
            question.level = level
            add_custom_card(question)
            saved += 1
    return saved
