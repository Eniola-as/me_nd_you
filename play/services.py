"""Applying actions to game rooms: the only code that changes a room.

Each action runs in one database transaction that locks the room row,
re-checks the actor's membership and the room's status, applies a request
id at most once, refuses actions based on an old version, and records the
change. Clients are told about a change only after it commits.
"""

import json
import time
import uuid
from datetime import timedelta
from functools import partial

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.consents import with_consents
from couples.models import Membership
from couples.access import membership_in
from game.models import EXPLICIT, PLAY_MODES, Question
from notifications import services as notifications

from . import comfort, games, history
from .cards import card_for_question, cards_for
from .groups import room_group_name, user_group_name
from .games import bet, play_style
from insights import counting as insight_counting

from .models import CoupleMode, GameRoom, RoomEvent, StyleRecord
from .modes import OWN_PACE


VALID_MODES = {value for value, _ in PLAY_MODES}


def now_ms():
    """The server's clock, in milliseconds: the only time a timed game
    (Emoji Decoder) ever uses. The browser's clock only shows it."""
    return int(time.time() * 1000)


class PlayError(Exception):
    reason = "error"


class Forbidden(PlayError):
    """Not an active member of the room's couple, or the room is closed."""

    reason = "forbidden"


class Invalid(PlayError):
    reason = "invalid"


class Locked(Forbidden):
    """The mode needs a higher comfort level than the couple plays at
    (Spicy Only below Spicy). Like Forbidden, nothing of the room is sent."""


class Stale(PlayError):
    """Someone else changed the room first. Carries the current snapshot."""

    reason = "stale"

    def __init__(self, snapshot):
        super().__init__("stale")
        self.snapshot = snapshot


def room_for(user, couple, game_key, variant):
    """This space's active room for a game and mode, created on first use.
    Forbidden unless the user is an active member of the space."""
    try:
        game = games.get_game(game_key)
    except games.ActionInvalid as error:
        raise Invalid(str(error)) from None
    if variant not in VALID_MODES or (game.variants is not None and variant not in game.variants):
        raise Invalid("Unknown game mode.")
    membership = membership_in(user, couple)
    if membership is None:
        raise Forbidden()
    couple = membership.couple
    if not comfort.mode_open(variant, couple.pk):
        raise Locked()
    room = _active_room(couple, game_key, variant)
    if room:
        return room
    state = games.get_game(game_key).start(cards_for(couple, variant), seed=games.new_seed())
    try:
        with transaction.atomic():
            return GameRoom.objects.create(couple=couple, game=game_key, variant=variant, state=state)
    except IntegrityError:  # The partner opened it at the same moment.
        return _active_room(couple, game_key, variant)


def snapshot(room, user):
    """The room as this user may see it. Raises Forbidden for non-members
    and closed rooms, so a revoked player never gets another update. A
    timed game's expired puzzle or reveal is settled first."""
    membership = _membership(user, room)
    if _timed(room):
        room = settle(room.pk) or room
    room = drop_explicit(room.pk) or room
    return _snapshot(room, user, membership)


def _snapshot(room, user, membership=None):
    # A caller that has just checked passes the membership on; the room may
    # have closed since.
    if membership is None or room.status != GameRoom.ACTIVE:
        membership = _membership(user, room)
    game = games.get_game(room.game)
    # Who Knows Who Best shows the next question to someone playing ahead.
    more = {"cards": cards_for(room.couple, room.variant)} if room.game == games.WhoKnowsGame.key else {}
    view = game.view(room.state, viewer_slot=membership.slot, **more)
    snap = {"type": "state", "game": room.game, "variant": room.variant, "version": room.version, "state": view}
    if game.shows_names:
        snap["names"] = _names(user, room)
    if getattr(game, "uses_clock", False):
        snap["now"] = now_ms()  # So the page can allow for its own clock being off.
    if getattr(game, "default_style", None):
        record = StyleRecord.objects.filter(space_id=room.couple_id, game=room.game).first()
        snap["best_round"] = (record.best_round if record else 0) or None  # 0: none yet.
        snap["best_bet_round"] = (record.best_bet_round if record else 0) or None
        snap["shelf"] = _shelf(game, record, membership.slot)
    return snap


def _shelf(game, record, slot):
    """The trophy shelf on the game's start screen (play_style), for this
    space only, the head-to-head from this player's side."""
    record = record or StyleRecord()
    titles = getattr(game, "titles", ())
    played = record.race_wins_1 + record.race_wins_2 + record.race_ties
    return {
        "title": play_style.title_for(record.solved, titles), "solved": record.solved,
        "next": play_style.next_milestone(record.solved), "next_title": _next_title(record.solved, titles),
        "best": record.best_round or None, "best_bet": record.best_bet_round or None,
        "badges": [game.badge_names[badge["key"]] for badge in record.badge_list()
                   if badge["key"] in game.badge_names],
        "race": {"you": getattr(record, f"race_wins_{slot}"), "partner": getattr(record, f"race_wins_{3 - slot}"),
                 "ties": record.race_ties} if played else None,
    }


def _next_title(solved, titles):
    upcoming = play_style.next_milestone(solved)
    return titles[play_style.TITLE_MILESTONES.index(upcoming)] if upcoming and titles else None


def _timed(room):
    return _timed_key(room.game)


def _timed_key(game_key):
    try:
        return getattr(games.get_game(game_key), "uses_clock", False)
    except games.ActionInvalid:
        return False


def settle(room_id):
    """A timed game (owner, 2026-11-28): end a puzzle whose time is up, or
    a reveal that has run its course, on every read or action, whoever is
    online. Under the room's lock, so it happens once; a separate change
    ("settle") in the room's history, with nothing in it."""
    with transaction.atomic():
        room = GameRoom.objects.select_for_update().filter(pk=room_id).first()
        if room is None or room.status != GameRoom.ACTIVE or not _timed(room):
            return room
        settled = games.get_game(room.game).settle(room.state, cards_for(room.couple, room.variant), now=now_ms(),
                                                   present=_present(room))
        if settled != room.state:
            before = room.state
            _commit(room, _record_round(room, room.state, settled), kind="settle", actor=None)
            insight_counting.count_round(room, "settle", before, room.state)
    return room


def drop_explicit(room_id, force=False):
    """While the emergency off switch is set (settings.EXPLICIT_QUESTIONS_OFF),
    a game holding explicit questions drops them, as when a player turns
    explicit questions off: they leave the deck and one on screen is
    replaced. Run whenever a game is opened or played; with force, whatever
    the switch says (manage.py drop_explicit_from_games). Returns the room,
    or None if there was nothing to look at."""
    from django.conf import settings

    if not (force or settings.EXPLICIT_QUESTIONS_OFF):
        return None
    keys = [f'"q:{pk}"' for pk in Question.objects.filter(category=EXPLICIT).values_list("pk", flat=True)]
    with transaction.atomic():
        room = GameRoom.objects.select_for_update().filter(pk=room_id).first()
        if room is None or room.status != GameRoom.ACTIVE:
            return room
        state_text = json.dumps(room.state)
        if not any(key in state_text for key in keys):
            return room
        refitted = games.get_game(room.game).refit(room.state, cards_for(room.couple, room.variant, explicit=False),
                                                   seed=games.new_seed())
        if refitted != room.state:
            _commit(room, refitted, kind="comfort", actor=None)
    return room


def apply_action(user, room_id, action, expected_version, request_id, payload=None):
    """Apply one player's action. In a timed game, anything expired is
    settled first, in its own transaction, so an action meant for a puzzle
    whose time ran out finds it over (Stale). "tick" (the page's timer
    reaching 0) does only that."""
    request_id = _uuid_or_none(request_id)
    if _timed_key(GameRoom.objects.filter(pk=room_id).values_list("game", flat=True).first()):
        settle(room_id)
    drop_explicit(room_id)  # The page may be behind it: then the action is Stale and it reloads.
    with transaction.atomic():
        room = GameRoom.objects.select_for_update().filter(pk=room_id).first()
        if room is None:
            raise Forbidden()
        membership = _membership(user, room)
        if action == "tick" and _timed(room):
            return room

        if request_id and RoomEvent.objects.filter(room=room, request_id=request_id).exists():
            return room  # A retry of a request that was already applied.
        current_mode = CoupleMode.objects.filter(couple_id=room.couple_id).values_list("mode", flat=True).first()
        if current_mode and room.variant != current_mode and room.variant not in OWN_PACE:
            # The couple switched modes (play.modes); this page hasn't followed yet.
            raise Invalid("You're playing another mode now.")
        if expected_version != room.version:
            raise Stale(_snapshot(room, user))

        game = games.get_game(room.game)
        clock = {"now": now_ms(), "present": _present(room, user)} if getattr(game, "uses_clock", False) else {}
        try:
            new_state = game.apply(
                room.state, action, actor_slot=membership.slot,
                cards=cards_for(room.couple, room.variant), payload=payload, **clock,
            )
        except games.ActionInvalid as error:
            raise Invalid(str(error)) from None
        previous_state = room.state
        new_state = history.on_action(room, action, previous_state, new_state)
        new_state = _record_round(room, previous_state, new_state)
        _commit(room, new_state, kind=action, actor=user, payload=payload, request_id=request_id)
        insight_counting.count_round(room, action, previous_state, new_state, user)
        _notify_answers(room, user, action, previous_state, new_state)
        _notify_turns(room, user, action, new_state)
        _notify_plays(room, user, membership.slot, action, previous_state, new_state)
    return room


def _present(room, actor=None):
    """The slots of the members who are in the space now (chat.presence: an
    open page), or left it less than PRESENCE_GRACE_MS ago, and whoever is
    acting. A timed game's next puzzle waits on "Ready?" for anyone else."""
    from chat import presence

    grace = timezone.now() - timedelta(milliseconds=play_style.PRESENCE_GRACE_MS)
    slots = set()
    for member in Membership.objects.active().filter(couple_id=room.couple_id):
        here = ((actor is not None and member.user_id == actor.pk)
                or presence.status(member.user_id, room.couple_id)["online"]
                or (member.last_seen_at is not None and member.last_seen_at >= grace))
        if here:
            slots.add(str(member.slot))
    return slots


def _record_round(room, before, after):
    """A Race / Team up round just ended: add it to the space's record for
    this game (play.models.StyleRecord): its solved puzzles and any new
    badge, Team up's best round (owner, 2026-11-28), and, when a Race game
    is over, who won it. The round is marked with what's new, for its end
    screen. Only ever adds; nobody is told. Returns the state to store."""
    ended = before.get("phase") != "round_over" and after.get("phase") == "round_over"
    if not ended or after.get("style") not in play_style.STYLES:
        return after
    game = games.get_game(room.game)
    record = StyleRecord.objects.select_for_update().filter(space_id=room.couple_id, game=room.game).first()
    if record is None:
        record = StyleRecord(space_id=room.couple_id, game=room.game)
    now = timezone.now()
    results = after.get("results") or []
    titles = getattr(game, "titles", ())
    title_before = play_style.title_for(record.solved, titles)
    # Each game's own rules for what's solved and what earns a badge.
    record.solved += game.solved_count(results)
    have = {badge["key"] for badge in record.badge_list()}
    new_badges = sorted(game.badges_earned(results) - have)
    record.badges = [*record.badge_list(), *({"key": key, "earned_at": now.isoformat()} for key in new_badges)]
    marks = {}
    # A bet round (play.games.bet) is only compared with bet rounds.
    best_field = "best_bet_round" if bet.is_bet_round(after.get("round")) else "best_round"
    if after["style"] == play_style.TEAM and play_style.is_new_best(after["team"], getattr(record, best_field)):
        setattr(record, best_field, after["team"])
        record.achieved_at = now
        marks["new_best"] = True
    if after["style"] == play_style.RACE and after.get("round", 0) >= play_style.ROUNDS_PER_GAME:
        winner = play_style.leader(after["totals"])
        if winner is None:
            record.race_ties += 1
        else:
            setattr(record, f"race_wins_{winner}", getattr(record, f"race_wins_{winner}") + 1)
    title = play_style.title_for(record.solved, titles)
    if new_badges:
        marks["new_badges"] = new_badges
    if title != title_before:
        marks["new_title"] = title
    record.save()
    if not marks:
        return after
    rounds = [*after["round_scores"][:-1], dict(after["round_scores"][-1], **marks)]
    return dict(after, round_scores=rounds)


def _notify_answers(room, user, action, before, after):
    """Private-answer games: "<name> answered" for the partner, and "your
    answers are revealed" for whoever answered first. No answer text.
    Mixed's questions too."""
    if room.game not in (games.AnswerRevealGame.key, games.MixedGame.key):
        return
    if action == "answer":
        notifications.mark_read(user, kind=notifications.ANSWERED, couple_id=room.couple_id, mode=room.variant)
        revealed = before.get("phase") != "revealed" and after.get("phase") == "revealed"
        kind = notifications.REVEALED if revealed else notifications.ANSWERED
        notifications.notify_partner(user, room.couple_id, kind, room.variant)
    elif action in ("next", "reset"):
        # The card moved on: those notifications no longer lead anywhere new.
        for member in Membership.objects.active().filter(couple_id=room.couple_id).select_related("user"):
            notifications.mark_read(member.user, kind=(notifications.ANSWERED, notifications.REVEALED),
                                    couple_id=room.couple_id, mode=room.variant)


def _notify_turns(room, user, action, after):
    """Truth or Dare and Challenges. A typed truth: "<name> answered their
    truth" (out loud, they're together). A dare or challenge: Done asks the
    partner, and their yes or not yet goes back. Never any text. All gone
    once the card moves on. Mixed's truths, dares and challenges too."""
    if room.game not in (games.TruthOrDareGame.key, games.ChallengeTurnsGame.key, games.MixedGame.key):
        return
    couple_id, mode = room.couple_id, room.variant
    if action == "respond" and (after.get("response") or {}).get("text"):
        notifications.notify_partner(user, couple_id, notifications.TRUTH_ANSWERED, mode)
    elif action == "done":
        notifications.mark_read(user, kind=notifications.DONE_NOT_YET, couple_id=couple_id)
        notifications.notify_partner(user, couple_id, notifications.DONE_CLAIMED, mode)
    elif action == "confirm":
        notifications.mark_read(user, kind=notifications.DONE_CLAIMED, couple_id=couple_id)
        verdict = notifications.DONE_CONFIRMED if after.get("done") == "confirmed" else notifications.DONE_NOT_YET
        notifications.notify_partner(user, couple_id, verdict, mode)
    elif action in ("choose", "draw", "next", "skip", "reset"):
        for member in Membership.objects.active().filter(couple_id=couple_id).select_related("user"):
            notifications.mark_read(member.user, kind=notifications.TURN_KINDS, couple_id=couple_id)


def _notify_plays(room, user, slot, action, before, after):
    """Would You Rather and Who Knows Who Best, played at different times:
    "<name> played. Your turn." once the game waits for the other player,
    and "revealed" for whoever played first. One of each at most while
    unread (notifications), so a whole visit is one alert; never a pick, an
    answer or a guess."""
    if room.variant in OWN_PACE:
        return _notify_own_pace(room, user, slot, action, before, after)
    if room.game not in (games.PickRevealGame.key, games.WhoKnowsGame.key):
        return
    if room.game == games.WhoKnowsGame.key and not settings.WHO_KNOWS_ALERTS:
        return
    if action not in ("pick", "submit", "judge", "next", "reset"):
        return
    couple_id, mode = room.couple_id, room.variant
    # They're here, playing.
    notifications.mark_read(user, kind=(notifications.YOUR_TURN, notifications.REVEALED), couple_id=couple_id, mode=mode)
    if action not in ("pick", "submit"):
        return
    if before.get("phase") != "revealed" and after.get("phase") in ("revealed", "reveal"):
        notifications.notify_partner(user, couple_id, notifications.REVEALED, mode)
    elif set(after.get("picks") or after.get("submissions") or {}) == {str(slot)}:
        notifications.notify_partner(user, couple_id, notifications.YOUR_TURN, mode)


def _notify_own_pace(room, user, slot, action, before, after):
    """The games at each player's own pace: "your turn" once this player has
    done all they can, and "revealed" when what the other was waiting for has
    come in (in Ayo that's their turn too)."""
    game, partner = games.get_game(room.game), 3 - slot
    couple_id, mode = room.couple_id, room.variant
    notifications.mark_read(user, kind=(notifications.YOUR_TURN, notifications.REVEALED, notifications.GAME_OVER),
                            couple_id=couple_id, mode=mode)
    if action in ("start", "new_game", "reset", "hide"):
        # In Ayo the first move may be theirs, and they aren't here to see it.
        if action in ("start", "new_game") and getattr(game, "turns", False) and str(partner) == after["turn"]:
            notifications.notify_partner(user, couple_id, notifications.YOUR_TURN, mode)
        return
    was, now = (game.view(state, viewer_slot=partner)["screen"] for state in (before, after))
    if was == "waiting" and now != "waiting":
        kind = (notifications.GAME_OVER if now == "end" else notifications.YOUR_TURN) if getattr(game, "turns", False) \
            else notifications.REVEALED
        notifications.notify_partner(user, couple_id, kind, mode)
    elif now not in ("waiting", "end") and game.view(after, viewer_slot=slot)["screen"] == "waiting":
        notifications.notify_partner(user, couple_id, notifications.YOUR_TURN, mode)


OWN_PACE_KEEP = timedelta(days=30)


def expire_own_pace(now=None):
    """What was typed or drawn in a game at your own pace that nobody has
    touched for OWN_PACE_KEEP goes, as when a space closes (play.daily_push's
    hourly job). Returns how many games."""
    old = GameRoom.objects.filter(variant__in=OWN_PACE, status=GameRoom.ACTIVE,
                                  updated_at__lt=(now or timezone.now()) - OWN_PACE_KEEP)
    done = 0
    for room_id in list(old.values_list("pk", flat=True)):
        with transaction.atomic():
            room = GameRoom.objects.select_for_update().get(pk=room_id)
            forgotten = games.get_game(room.game).forget_answers(room.state)
            if forgotten != room.state:
                _commit(room, forgotten, kind="expired", actor=None)
                done += 1
    return done


def add_custom_card(question):
    """Put a couple's new custom question into their open rooms for its mode."""
    if question.space_id is None:
        return
    if not comfort.card_allowed(question.level, comfort.couple_level(question.space_id)):
        return  # Above the couple's level: it waits until they both choose it.
    card = card_for_question(question)
    rooms = GameRoom.objects.filter(couple_id=question.space_id, status=GameRoom.ACTIVE)
    for room_id in rooms.filter(variant__in=[question.mode, "mixed"]).values_list("pk", flat=True):
        with transaction.atomic():
            room = GameRoom.objects.select_for_update().get(pk=room_id)
            new_state = games.get_game(room.game).insert_card(room.state, card, seed=games.new_seed())
            if new_state != room.state:
                _commit(room, new_state, kind="insert_card", actor=None, payload={"key": card["key"]})


def notify_user_signed_out(user_id):
    """Close every open game connection of this user."""
    layer = get_channel_layer()
    if layer is not None:
        async_to_sync(layer.group_send)(user_group_name(user_id), {"type": "user.signed_out"})


def notify_room(room_id, version):
    """Tell connected players that a new version exists. Each connection
    then builds its own player's view, so no private data is broadcast."""
    layer = get_channel_layer()
    if layer is not None:
        async_to_sync(layer.group_send)(
            room_group_name(room_id), {"type": "room.updated", "version": version}
        )


def _commit(room, new_state, kind, actor, payload=None, request_id=None):
    """Store the next version and its event; notify only after commit."""
    previous = room.version
    # Compare-and-set backs up the row lock (a no-op on SQLite).
    updated = GameRoom.objects.filter(pk=room.pk, version=previous).update(
        state=new_state, version=previous + 1
    )
    if not updated:
        raise Stale(None)
    room.state, room.version = new_state, previous + 1
    RoomEvent.objects.create(
        room=room, version=room.version, kind=kind, actor=actor,
        payload=_event_payload(kind, payload), request_id=request_id,
    )
    transaction.on_commit(partial(notify_room, room.pk, room.version))


def _event_payload(kind, payload):
    # Keep answers (a truth's too), Would You Rather picks, reactions,
    # Emoji Decoder guesses and Who Knows Who Best answers, guesses and
    # Got it / Not quite out of the history; the room state holds them
    # until the card (or the round) moves on.
    # Bet round hearts too: hidden until the reveal (play.games.bet).
    return {} if kind in ("answer", "react", "pick", "respond", "guess", "submit", "judge", "bet",
                           "write", "vote", "hide", "sketch") else (payload or {})


def _membership(user, room):
    if room.status != GameRoom.ACTIVE or not getattr(user, "is_authenticated", False):
        raise Forbidden()
    membership = with_consents(Membership.objects.active()).filter(user=user, couple_id=room.couple_id).first()
    # Missing a required consent (or not yet accepting a new policy
    # version) counts as no access, on connect and on every action/update.
    if membership is None or not membership.all_consents:
        raise Forbidden()
    if not comfort.mode_open(room.variant, room.couple_id):
        raise Locked()
    return membership


def _names(user, room):
    """Display names for turn banners; never an email address."""
    partner = (
        Membership.objects.active().filter(couple_id=room.couple_id).exclude(user=user)
        .select_related("user").first()
    )
    return {"me": user.display_name, "partner": partner.user.name_in(room.couple_id) if partner else user.nobody_in(room.couple_id)}


def _active_room(couple, game_key, variant):
    return GameRoom.objects.filter(
        couple=couple, game=game_key, variant=variant, status=GameRoom.ACTIVE
    ).first()


def _uuid_or_none(value):
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise Invalid("Bad request id.") from None
