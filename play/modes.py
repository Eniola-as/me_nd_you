"""The couple's shared game mode (owner, 2026-10-29).

The first mode starts straight away. After that, a change is a request the
other partner must accept; while it's pending nothing changes, so the
current card or turn carries on. Declined or cancelled keeps the current
mode. Accepted: the new mode starts (fresh if never played; each mode's room
keeps its own progress for when the couple switches back), and the mode
being left loses its unrevealed answers and picks, as Next does.

Every change locks the couple's row, checks the version the page last saw
(a stale request changes nothing and gets the latest state), and tells both
partners' open member pages after the change commits."""

from functools import partial

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import IntegrityError, transaction

from couples.models import Membership
from couples.access import membership_in
from game.levels import LEVELS
from game.models import PLAY_MODES
from notifications import services as notifications

from . import comfort
from .games import get_game
from .groups import mode_group_name
from .models import CoupleMode, GameRoom

LABELS = dict(PLAY_MODES)
LEVEL_LABELS = dict(LEVELS)
# Which game each mode plays: turn-based Truth or Dare and Challenges,
# private answers for Questions and Spicy Only (owner, 2026-10-29), private
# picks for Would You Rather, and for Mixed each card its own mode's way
# (owner, 2026-11-26). A couple's earlier Spicy deck (the shared-deck room)
# is left as it was; Spicy starts a fresh private-answers deck.
MODE_GAMES = {
    "questions": "answer_reveal",
    "would": "pick_reveal",
    "truth": "truth_or_dare",
    "challenge": "challenge_turns",
    "spicy": "answer_reveal",
    "mixed": "mixed_turns",
    "emoji": "emoji_decoder",  # Emoji Decoder (owner, 2026-11-28).
    "wave": "wavelength",  # Same Wavelength.
    "truths": "two_truths",  # Two Truths and a Lie.
    "ayo": "ayo",  # Ayo, the seed game.
    "draw": "draw_guess",  # Draw & Guess.
    "who_knows": "who_knows",  # Who Knows Who Best (docs/WHO_KNOWS_PLAN.md).
}

# Played at each player's own pace, over days if they like, so they're never
# the space's current mode: they're open beside whatever it's playing, and
# nobody has to accept a switch (2026-12-24).
OWN_PACE = ("wave", "draw", "truths", "ayo")


class ModeError(Exception):
    pass


class Invalid(ModeError):
    pass


class Forbidden(ModeError):
    pass


class Stale(ModeError):
    def __init__(self, snapshot):
        super().__init__("The mode changed; here is the latest.")
        self.snapshot = snapshot


def _couple(user, couple):
    """This space, if the user is an active member of it."""
    membership = membership_in(user, couple)
    if membership is None:
        raise Forbidden()
    return membership.couple


def _valid(mode):
    if mode not in MODE_GAMES:
        raise Invalid("Unknown game mode.")
    if mode in OWN_PACE:
        raise Invalid("Open this one whenever you like. Nobody has to switch.")


def _unlocked(couple, mode):
    """Spicy Only needs both partners at Spicy (play.comfort), and is never
    in a friends space."""
    if not comfort.mode_allowed(mode, comfort.couple_level(couple.pk)):
        friends = getattr(couple, "kind", None) == "friends"
        raise Invalid(comfort.FRIENDS_LOCKED_MODE_MESSAGE if friends else comfort.LOCKED_MODE_MESSAGE)


def snapshot(couple, viewer):
    """What one partner's page shows: the current mode, the version to send
    back, and any pending request (and whether it's theirs)."""
    row = CoupleMode.objects.filter(couple=couple).first()
    # The level the couple plays at, never whose setting it is.
    level = comfort.couple_level(couple.pk)
    if row is None:
        return {"mode": None, "label": None, "version": 0, "pending": None, "level": level}
    pending = None
    if row.pending_mode:
        pending = {"mode": row.pending_mode, "by_you": row.requested_by_id == viewer.pk}
    return {"mode": row.mode, "label": LABELS[row.mode], "version": row.version, "pending": pending,
            "level": level}


def page_context(user, couple):
    """For the mode banner on a space's pages: the state and the partner's name."""
    from couples.services import partner_in

    if membership_in(user, couple) is None:
        return {"mode_state": None}
    partner = partner_in(user, couple)
    state = snapshot(couple, user)
    if state["pending"]:
        state["pending"]["label"] = LABELS[state["pending"]["mode"]]
    return {"mode_state": state, "mode_partner": partner.name_in(couple) if partner else f"Your {couple.other_word}",
            "level_label": LEVEL_LABELS[state["level"]], "locked_mode_message": comfort.LOCKED_MODE_MESSAGE}


def own_pace(user, couple):
    """The own-pace games for this member's pages: [{mode, label, line}],
    `line` saying where an open one stands for them."""
    membership = membership_in(user, couple)
    if membership is None:
        return []
    rooms = {room.variant: room for room in GameRoom.objects.filter(
        couple=membership.couple, variant__in=OWN_PACE, status=GameRoom.ACTIVE)}
    lines = {"choose": "", "waiting": "Waiting for them", "end": "Finished. Play again?"}
    out = []
    for mode in OWN_PACE:
        room = rooms.get(mode)
        screen = get_game(MODE_GAMES[mode]).view(room.state, membership.slot)["screen"] if room else "choose"
        out.append({"mode": mode, "label": LABELS[mode], "line": lines.get(screen, "Your turn"),
                    "your_turn": screen not in lines})
    return out


# Every game, in order, with one line on each, in the two ways there are to
# play (owner, 2026-12-26, "games first").
MENU = [
    ("Take turns", "Play any time, even when one of you is busy", [
        ("ayo", "Sow, capture, win"),
        ("truths", "Two are true. Catch the lie"),
        ("draw", "Draw it, they guess it"),
        ("wave", "Can you say the same thing?"),
    ]),
    ("Together", "Both on your phones, at the same time", [
        ("questions", "Answer privately, reveal together"),
        ("would", "Pick yours, guess theirs"),
        ("who_knows", "How well do you know each other?"),
        ("truth", "Take turns: tell it or do it"),
        ("emoji", "Race to decode the emoji"),
        ("challenge", "Dares you do for each other"),
        ("mixed", "A bit of everything"),
        ("spicy", ""),  # Its line is why it's locked (play.comfort).
    ]),
]


def menu(user, couple):
    """The games on a space's page: {first, games}. `first` is the big one: a
    game where it's this member's turn, or the one both are in, or a good one
    to start with. `games` is every game, always in the same place:
    [{title, line, games: [{mode, label, note, tag, your_turn, playing}]}]"""
    if membership_in(user, couple) is None:
        return {"first": None, "games": []}
    now = current_mode(user, couple)
    open_ones = {game["mode"]: game for game in own_pace(user, couple)}
    groups = []
    for title, line, entries in MENU:
        tiles = []
        for mode, note in entries:
            if mode == "spicy" and couple.kind == "friends":
                continue
            own = open_ones.get(mode, {})
            turn, playing = bool(own.get("your_turn")), mode == now
            tiles.append({"mode": mode, "label": LABELS[mode], "note": note if turn else own.get("line") or note,
                          "tag": "Your turn" if turn else "Playing now" if playing else "",
                          "your_turn": turn, "playing": playing})
        groups.append({"title": title, "line": line, "games": tiles})
    tiles = [tile for group in groups for tile in group["games"]]
    first = (next((tile for tile in tiles if tile["your_turn"]), None)
             or next((tile for tile in tiles if tile["playing"]), None))
    if first:
        first = {**first, "note": "It's your turn" if first["your_turn"] else "You two are in this one"}
    else:
        first = {**next(tile for tile in tiles if tile["mode"] == "who_knows"), "note": "New here? Start with this one"}
    return {"first": first, "games": groups}


def current_mode(user, couple):
    """This space's current mode, or None (not a member, or nothing started)."""
    if membership_in(user, couple) is None:
        return None
    row = CoupleMode.objects.filter(couple=couple).first()
    return row.mode if row else None


def start(user, couple, mode):
    """Set the first mode. If one is already set, nothing changes."""
    _valid(mode)
    couple = _couple(user, couple)
    _unlocked(couple, mode)
    try:
        with transaction.atomic():
            row = CoupleMode.objects.create(couple=couple, mode=mode)
    except IntegrityError:
        return snapshot(couple, user)  # Already started (maybe a moment ago).
    _tell_both(couple, row, "started", mode, actor=user)
    return snapshot(couple, user)


def request_switch(user, couple, mode, version):
    _valid(mode)
    with transaction.atomic():
        couple, row = _locked(user, couple, version)
        if row.pending_mode:
            raise Invalid("A switch is already waiting for an answer.")
        if mode == row.mode:
            raise Invalid("You're already playing that.")
        _unlocked(couple, mode)
        if couple.memberships.active().count() < 2:  # Nobody to ask yet.
            _leave(couple, row.mode)
            row.mode = mode
            _save(row)
            _tell_both(couple, row, "switched", mode, actor=user)
            return snapshot(couple, user)
        row.pending_mode, row.requested_by = mode, user
        _save(row)
        _tell_both(couple, row, "requested", mode, actor=user)
        # Stored too, for a partner who isn't in the app right now.
        notifications.notify_partner(user, couple.pk, notifications.MODE_REQUESTED, mode)
    return snapshot(couple, user)


def respond(user, couple, accept, version):
    """The other partner accepts or declines the pending switch."""
    with transaction.atomic():
        couple, row = _locked(user, couple, version)
        if not row.pending_mode:
            raise Invalid("There's no switch waiting.")
        if row.requested_by_id == user.pk:
            raise Invalid("Your partner has to answer your request.")
        requested = row.pending_mode
        if accept:
            _unlocked(couple, requested)
            _leave(couple, row.mode)
            row.mode = requested
        row.pending_mode, row.requested_by = "", None
        _save(row)
        _tell_both(couple, row, "switched" if accept else "declined", requested, actor=user)
        notifications.mark_read(user, kind=notifications.MODE_REQUESTED, couple_id=couple.pk)
        if accept:
            notifications.notify_partner(user, couple.pk, notifications.MODE_SWITCHED, requested)
    return snapshot(couple, user)


def cancel(user, couple, version):
    """The partner who asked takes the request back."""
    with transaction.atomic():
        couple, row = _locked(user, couple, version)
        if not row.pending_mode or row.requested_by_id != user.pk:
            raise Invalid("There's no request of yours to cancel.")
        requested = row.pending_mode
        row.pending_mode, row.requested_by = "", None
        _save(row)
        _tell_both(couple, row, "cancelled", requested, actor=user)
        # The partner's "wants to switch" no longer applies.
        for member in couple.memberships.active().exclude(user=user).select_related("user"):
            notifications.mark_read(member.user, kind=notifications.MODE_REQUESTED, couple_id=couple.pk)
    return snapshot(couple, user)


def _locked(user, couple, version):
    couple = _couple(user, couple)
    row = CoupleMode.objects.select_for_update().filter(couple=couple).first()
    if row is None:
        raise Invalid("Start a game mode first.")
    if row.version != version:
        raise Stale(snapshot(couple, user))
    return couple, row


def _save(row):
    row.version += 1
    row.save()


def _leave(couple, mode):
    """Delete the unrevealed answers or picks of the mode being left (its
    deck and position stay for when the couple comes back)."""
    from . import services

    game = get_game(MODE_GAMES[mode])
    if not hasattr(game, "forget_answers"):
        return
    room = GameRoom.objects.select_for_update().filter(
        couple=couple, game=game.key, variant=mode, status=GameRoom.ACTIVE).first()
    if room is None:
        return
    forgotten = game.forget_answers(room.state)
    if forgotten != room.state:
        services._commit(room, forgotten, kind="mode_left", actor=None)


def _tell_both(couple, row, event, mode, actor):
    members = Membership.objects.active().filter(couple=couple).select_related("user")
    users = [m.user for m in members]
    for user in users:
        partner = next((u for u in users if u.pk != user.pk), None)
        message = {
            "event": event,
            "mode": mode,
            "by_you": actor.pk == user.pk,
            "partner": partner.name_in(couple) if partner else f"Your {couple.other_word}",
        }
        transaction.on_commit(partial(notify, user.pk, couple.pk, message))


def notify(user_id, couple_id, message):
    """Tell one member's pages of this space (never their other spaces')."""
    layer = get_channel_layer()
    if layer is not None:
        async_to_sync(layer.group_send)(mode_group_name(user_id, couple_id), {"type": "couple.mode", **message})
