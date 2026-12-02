"""Saved answer history for Questions (owner, 2026-11-26).

Off by default. Each partner turns "Save our answers" on or off, and sees
the other's choice; cards are saved only while both have it on. Turning it
off stops saving and keeps what is saved. Only a revealed card is saved:
its question's text and level, both answers with their authors, and the
emoji reactions until the card moves on. A lone answer is still deleted
unseen on Next, and Spicy Only is never saved.

Everything readable is encrypted with the chat keys (chat.crypto), so it
rotates with them. Without a key nothing is saved; never in plain text.
"""

import logging

from chat import crypto
from couples.models import Membership
from game.levels import SPICY
from game.models import CustomQuestion, Question

from .models import AnswerRecord, SavedAnswer, SavedReaction

logger = logging.getLogger(__name__)

GAME, MODE = "answer_reveal", "questions"


def set_saving(user, couple, on):
    """Turn this member's own choice on or off, in this space."""
    from couples.access import membership_in

    membership = membership_in(user, couple)
    if membership is None:
        return
    Membership.objects.filter(pk=membership.pk).update(save_answers=bool(on))
    if on:  # Now both? The Daily Question's revealed days still showing are kept.
        from .daily import save_showing

        save_showing(membership.couple)


def choices(user, couple):
    """{"mine": bool, "partner": bool} in this space, for its settings. A
    shared choice: each partner sees the other's."""
    from couples.access import membership_in

    membership = membership_in(user, couple)
    members = (Membership.objects.active().filter(couple_id=membership.couple_id) if membership
               else Membership.objects.none())
    mine = partner = False
    for member in members:
        if member.user_id == user.pk:
            mine = member.save_answers
        else:
            partner = member.save_answers
    return {"mine": mine, "partner": partner}


def saving_on(couple_id):
    """Both members are here and both have it on."""
    on = list(Membership.objects.active().filter(couple_id=couple_id).values_list("save_answers", flat=True))
    return len(on) == 2 and all(on)


def on_action(room, action, before, after):
    """Called by play.services inside the room's transaction, before the new
    state is stored. Returns the state to store: on a saved reveal it
    carries the record's id ("saved", never sent to players), so reactions
    reach this reveal's record only."""
    if room.game != GAME or room.variant != MODE:
        return after
    if action == "answer" and before.get("phase") != "revealed" and after.get("phase") == "revealed":
        if saving_on(room.couple_id):
            record = _save(room, after)
            if record is not None:
                return dict(after, saved=record.pk)
    elif action == "react" and after.get("saved"):
        _save_reactions(after["saved"], room.couple_id, after.get("reactions", {}))
    return after


def _authors(couple_id):
    return dict(Membership.objects.active().filter(couple_id=couple_id).values_list("slot", "user_id"))


def _save(room, state):
    card = state["current"]
    try:
        question = crypto.encrypt(card["text"])
        answers = {int(slot): crypto.encrypt(text) for slot, text in state["answers"].items()}
    except crypto.ChatKeyMissing:
        logger.warning("Answer history: no encryption key set, so a revealed card wasn't saved.")
        return None
    authors = _authors(room.couple_id)
    record = AnswerRecord.objects.create(couple_id=room.couple_id, card=card["key"], question=question,
                                         level=_level(card["key"]))
    SavedAnswer.objects.bulk_create(
        SavedAnswer(record=record, author_id=authors[slot], body=body) for slot, body in answers.items()
    )
    return record


def _level(key):
    """The card's level now; a custom question not reviewed yet counts as
    Spicy, as in play."""
    kind, _, pk = key.partition(":")
    model = {"q": Question, "c": CustomQuestion}.get(kind)
    level = model.objects.filter(pk=pk).values_list("level", flat=True).first() if model and pk.isdigit() else None
    return level or SPICY


def _save_reactions(record_id, couple_id, reactions):
    """Make the record's reactions match the game's ({answer's slot:
    {reactor's slot: emoji}}). The record may have been deleted."""
    authors = _authors(couple_id)
    by_author = {a.author_id: a for a in SavedAnswer.objects.filter(record_id=record_id, record__couple_id=couple_id)}
    SavedReaction.objects.filter(answer__in=by_author.values()).delete()
    SavedReaction.objects.bulk_create(
        SavedReaction(answer=by_author[authors[int(owner)]], user_id=authors[int(reactor)], emoji=emoji)
        for owner, by in reactions.items() for reactor, emoji in by.items()
        if authors.get(int(owner)) in by_author and int(reactor) in authors
    )


def source(record):
    """Where a saved card came from: "daily_question" (key "d:<day>",
    play.daily) or "questions"."""
    return "daily_question" if record.card.startswith("d:") else "questions"


def source_label(record):
    return "Daily Question" if source(record) == "daily_question" else "Questions"


CANT_SHOW_CARD = "This card can't be shown."
CANT_SHOW_ANSWER = "This answer can't be shown."
PAGE_SIZE = 20


def records_for(user, couple):
    """(cards, hidden): this space's saved cards this member may see now,
    newest first, decrypted; and whether any are hidden because they are
    above the level the couple plays at (kept, not deleted)."""
    from couples.access import membership_in
    from couples.services import partner_in

    from .comfort import card_allowed, couple_level

    membership = membership_in(user, couple)
    if membership is None:
        return [], False
    couple = membership.couple
    level = couple_level(couple.pk)
    partner = partner_in(user, couple)
    partner_name = partner.name_in(couple) if partner else f"Your {couple.other_word}"
    records = AnswerRecord.objects.filter(couple=couple).order_by("-revealed_at", "-pk").prefetch_related(
        "answers__reactions")
    cards, hidden = [], False
    for record in records:
        if not card_allowed(record.level, level):
            hidden = True
            continue
        answers = sorted(record.answers.all(), key=lambda answer: answer.author_id != user.pk)  # Yours first.
        cards.append({
            "id": record.pk,
            "source": source_label(record),
            "question": crypto.decrypt(record.question) or CANT_SHOW_CARD,
            "revealed_at": record.revealed_at,
            "answers": [{
                "who": "You" if answer.author_id == user.pk else partner_name,
                "text": crypto.decrypt(answer.body) or CANT_SHOW_ANSWER,
                "reactions": [reaction.emoji for reaction in answer.reactions.all()],
            } for answer in answers],
        })
    return cards, hidden


def delete_record(user, couple, record_id):
    """Either partner deletes one of this space's saved cards, for both.
    True if one went."""
    from couples.access import membership_in

    membership = membership_in(user, couple)
    if membership is None:
        return False
    deleted, _ = AnswerRecord.objects.filter(couple_id=membership.couple_id, pk=record_id).delete()
    return bool(deleted)


def delete_all(user, couple):
    """Either partner deletes every saved card of this space, for both,
    including any hidden while the couple plays below their level. Returns
    how many."""
    from couples.access import membership_in

    membership = membership_in(user, couple)
    if membership is None:
        return 0
    records = AnswerRecord.objects.filter(couple_id=membership.couple_id)
    count = records.count()
    records.delete()
    return count
