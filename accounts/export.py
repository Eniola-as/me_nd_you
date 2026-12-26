"""Download my data: everything Me & You holds that is this user's, as JSON.

Covers every space (couple and friends) that is open or closed less than
30 days ago (they become eligible for deletion after that). The partner's own messages,
reactions, email and name are theirs, so they're left out. So are their
custom questions above the level the couple plays at (comfort levels,
owner 2026-11-26): a Sweet export leaves out what you chose not to see.
Saved answers (owner, 2026-11-26) are shared by both: a saved card comes
in full, with both answers and their reactions, at or below that level."""

from urllib.parse import urlsplit

from django.conf import settings
from django.utils import timezone

from chat import crypto
from chat.models import ChatMessage, ChatReaction
from couples import starter
from couples.models import CLOSED_SPACE_RETENTION, FRIENDS, Membership
from game.levels import SWEET, lowest
from game.models import CustomQuestion
from insights.models import ActivityDay, Step
from play import daily, history, moments, notes, taste
from play.comfort import card_allowed, mode_allowed
from play.games import get_game
from play.models import AnswerRecord, DailyPush, GameRoom, StyleRecord


def _time(value):
    return value.isoformat() if value else None


def exportable_memberships(user, now=None):
    """The user's memberships whose space is open or closed within 30 days."""
    now = now or timezone.now()
    memberships = Membership.objects.filter(user=user).select_related("couple").order_by("joined_at", "pk")
    return [m for m in memberships
            if m.couple.closed_at is None or m.couple.closed_at > now - CLOSED_SPACE_RETENTION]


def _space(user, membership):
    couple = membership.couple
    # The level the couple plays (or played) at: the lower of both
    # settings, including a member who has left a closed space.
    level = (SWEET if couple.kind == FRIENDS
             else lowest(Membership.objects.filter(couple=couple).values_list("comfort", flat=True)))
    space = {
        "kind": couple.kind,  # "couple" or "friends".
        "status": "closed" if couple.closed_at else "active",
        "created_at": _time(couple.created_at),
        "you_joined_at": _time(membership.joined_at),
        "you_left_at": _time(membership.left_at),
        "you_last_opened_at": _time(membership.last_opened_at),
        "you_last_seen_at": _time(membership.last_seen_at),
        # Your settings here: a friends space always plays at Sweet.
        "your_comfort_level": SWEET if couple.kind == FRIENDS else membership.comfort,
        "your_save_answers_choice": membership.save_answers,
        # "Use my saved Daily answers in Who Knows Who Best".
        "your_daily_answers_in_who_knows_choice": membership.daily_in_quiz,
        # What you said about the two of you and your topics; never the other's.
        "your_stage_and_topics": taste.mine(membership),
        # How far you've read the chat: the id of the last message you've seen.
        "your_chat_read_up_to": membership.chat_read_up_to,
        # The time zone that sets this space's day; null until known.
        "day_time_zone": couple.day_zone or None,
    }
    if couple.kind != FRIENDS:
        # Your own explicit-questions switch (play.comfort); never the other's.
        space["your_explicit_questions_choice"] = membership.explicit_ok
    if couple.closed_at:
        space["closed_at"] = _time(couple.closed_at)
        space["deleted_after"] = _time(couple.closed_at + CLOSED_SPACE_RETENTION)
    space["custom_questions"] = [
        {
            "text": q.text,
            "mode": q.mode,
            "kind": q.kind or None,
            "created_at": _time(q.created_at),
            # True: you wrote it; False: your partner did; null: added before
            # authors were recorded.
            "yours": None if q.author_id is None else q.author_id == user.pk,
            # Sweet or Spicy; null: added before comfort levels, not reviewed.
            "level": q.level,
        }
        for q in CustomQuestion.objects.filter(space=couple).order_by("created_at", "pk")
        if q.author_id == user.pk or card_allowed(q.level, level)
    ]
    # The space's record per Race / Team up game (play.models.StyleRecord):
    # Team up's best round, puzzles solved, badges, and the Race head-to-head
    # from your side.
    mine = membership.slot
    best = {r.game: {
        "best_round": r.best_round or None, "best_bet_round": r.best_bet_round or None,
        "achieved_at": _time(r.achieved_at) if r.achieved_at else None,
        "puzzles_solved": r.solved,
        "badges": [{"badge": b["key"], "earned_at": b["earned_at"]} for b in r.badge_list()],
        "race_record": {"you": getattr(r, f"race_wins_{mine}"),
                        "the_other_person": getattr(r, f"race_wins_{3 - mine}"), "ties": r.race_ties},
    } for r in StyleRecord.objects.filter(space=couple)}
    space["game_rooms"] = [
        {
            "game": room.game,
            "mode": room.variant,
            "status": room.status,
            "version": room.version,
            "updated_at": _time(room.updated_at),
            # Spicy Only below Spicy keeps its progress for later, unshown.
            "state": (get_game(room.game).view(room.state, viewer_slot=membership.slot)
                      if mode_allowed(room.variant, level) else None),
            **({"scoreboard": best[room.game]} if room.game in best else {}),
        }
        for room in GameRoom.objects.filter(couple=couple).order_by("created_at", "pk")
    ]
    space["saved_answers"] = _saved_answers(user, couple, level)
    # Your Daily Question answers; the other's only for a day both answered.
    space["daily_question"] = daily.export_for(user, couple)
    # The days you both answered (dates only) and how many.
    space["daily_question_days"] = daily.days_for_export(couple)
    # Your wins, thank-yous and replies, and the space's dates (Moments).
    space["your_notes"] = notes.export_for(user, couple)
    space["dates"] = moments.export_for(couple)
    # Three quick picks (couples.starter).
    space["three_quick_picks"] = starter.export_for(user, couple)
    space["chat_messages"] = [
        # A reply: only the id of the message it answers (never its text).
        # A locked one only opens on your phone (chat.keys).
        {"id": m.pk, "text": None if m.chat_key else crypto.decrypt(m.body),
         **({"end_to_end_encrypted": True} if m.chat_key else {}), "sent_at": _time(m.created_at), "reply_to": m.replies_to}
        for m in ChatMessage.objects.filter(couple=couple, author=user).order_by("pk")
    ]
    space["chat_reactions"] = [
        {"message_id": r.message_id, "on_your_message": r.message.author_id == user.pk,
         "emoji": r.emoji, "reacted_at": _time(r.created_at)}
        for r in ChatReaction.objects.filter(message__couple=couple, user=user).select_related("message")
        .order_by("created_at", "pk")
    ]
    return space


def _saved_answers(user, couple, level):
    """Saved Questions cards (play.history), oldest first. Your own answers
    always; a card in full, with your partner's answer and the reactions,
    only at or below the level the couple plays at (as for custom
    questions). Above it, only your own answer, without the card."""
    cards = []
    records = AnswerRecord.objects.filter(couple=couple).order_by("revealed_at", "pk").prefetch_related(
        "answers__reactions")
    for record in records:
        full = card_allowed(record.level, level)
        answers = sorted(record.answers.all(), key=lambda answer: answer.author_id != user.pk)  # Yours first.
        if not full:
            answers = [answer for answer in answers if answer.author_id == user.pk]
            if not answers:
                continue
        cards.append({
            "from": history.source(record),  # "questions" or "daily_question".
            "question": crypto.decrypt(record.question) if full else None,
            "level": record.level,
            "saved_at": _time(record.revealed_at),
            "answers": [{
                "yours": answer.author_id == user.pk,
                "text": crypto.decrypt(answer.body),
                "reactions": [{"yours": reaction.user_id == user.pk, "emoji": reaction.emoji}
                              for reaction in answer.reactions.all()] if full else [],
            } for answer in answers],
        })
    return cards


def export_for(user):
    now = timezone.now()
    return {
        "about": (
            "Your data from Me & You. Game state is shown as you see it, including only your private "
            "answers until they are revealed. Chat messages are your own; the other person's are theirs."
        ),
        "exported_at": _time(now),
        "policy_version": settings.POLICY_VERSION,
        "account": {
            "email": user.email,
            "display_name": user.display_name,
            "joined_at": _time(user.date_joined),
            "last_sign_in": _time(user.last_login),
            "email_verified_at": _time(user.email_verified_at),
            # Your time zone, for your notification times; null until known.
            "time_zone": user.time_zone or None,
            # Your Daily Question notification settings.
            "daily_question_pushes": user.daily_push,
            "daily_question_hour": user.daily_push_hour,
        },
        "consents": [
            {"kind": c.kind, "description": c.get_kind_display(), "policy_version": c.policy_version,
             "given_at": _time(c.given_at)}
            for c in user.consents.order_by("given_at", "pk")
        ],
        "spaces": [_space(user, m) for m in exportable_memberships(user, now)],
        # What kind of thing happened and when; notifications hold no content.
        "notifications": [
            {"kind": n.kind, "mode": n.mode or None, "created_at": _time(n.created_at),
             "updated_at": _time(n.updated_at), "read_at": _time(n.read_at)}
            for n in user.notifications.order_by("created_at", "pk")
        ],
        # Devices with push notifications on (the push service's address only).
        "push_devices": [
            {"push_service": urlsplit(s.endpoint).netloc, "turned_on_at": _time(s.created_at)}
            for s in user.push_subscriptions.order_by("created_at", "pk")
        ],
        # Daily Question notifications sent to you (kept a week, for the
        # limit of two a day): which kind and when, nothing else.
        "daily_question_pushes": [
            {"kind": p.kind, "sent_at": _time(p.sent_at)}
            for p in DailyPush.objects.filter(user=user).order_by("sent_at", "pk")
        ],
        # Drawings of yours you shared by link, until they come down.
        "shared_drawings": [
            {"shared_at": _time(d.created_at), "word": d.word, "strokes": d.strokes}
            for d in user.shared_drawings.order_by("created_at", "pk")
        ],
        # The screens and buttons you used (kept 30 days), for fixing problems.
        "screens_and_buttons": [
            {"at": _time(s.at), "screen": s.screen, "what": s.what or s.kind, "device": s.phone or None}
            for s in Step.objects.filter(trail__user=user)
        ],
        # The days you used the app (kept 35 days), for usage counting.
        "activity_days": [
            d.isoformat() for d in ActivityDay.objects.filter(user=user).order_by("date").values_list("date", flat=True)
        ],
    }
