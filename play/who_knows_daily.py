"""Who Knows Who Best's questions from saved Daily answers
(docs/WHO_KNOWS_PLAN.md §6; owner, 2026-12-11).

A saved Daily Question answer becomes a question about its author only
while all of these are true:
- it's saved (play.history): kept only while both members have "Save our
  answers" on, and only after both answered and saw the reveal; and saving
  is still on for both now;
- it's a Daily Question card ("d:<day>", play.daily), saved at Sweet: never
  a Questions card, never an explicit question's;
- it's from this space, and its author is still a member of it;
- its author has turned on "Use my saved Daily answers in Who Knows Who
  Best" here (off by default; the other person sees it);
- it can be read with the chat keys, and it's 3 to 60 characters (a long
  answer can't be guessed). Answers are never edited or summarised.

Checked again whenever a question's turn comes, so deleting an answer, or
turning saving or the switch off, takes it out of a game at once. The game
(play.games.who_knows) decides where they go."""

import zoneinfo

from django.utils import timezone

from chat import crypto
from couples.models import Membership
from game.levels import SWEET

from .history import saving_on
from .models import SavedAnswer

ROUND = "daily"  # play.games.who_knows.DAILY
CATEGORY = "Daily Question"
SHORTEST, LONGEST = 3, 60
KEY = "wd"


def set_choice(user, couple, on):
    """Turn this member's own switch on or off, in this space."""
    from couples.access import membership_in

    membership = membership_in(user, couple)
    if membership is not None:
        Membership.objects.filter(pk=membership.pk).update(daily_in_quiz=bool(on))


def choices(user, couple):
    """{"mine": bool, "partner": bool} in this space: each sees the other's."""
    mine = partner = False
    for member in Membership.objects.active().filter(couple_id=couple.pk):
        if member.user_id == user.pk:
            mine = member.daily_in_quiz
        else:
            partner = member.daily_in_quiz
    return {"mine": mine, "partner": partner}


def _answers(couple):
    """Saved Daily answers whose authors are here with the switch on, and
    their slots; none while saving is off."""
    if not saving_on(couple.pk):
        return SavedAnswer.objects.none(), {}
    slots = dict(Membership.objects.active().filter(couple_id=couple.pk, daily_in_quiz=True)
                 .values_list("user_id", "slot"))
    answers = (SavedAnswer.objects.filter(record__couple_id=couple.pk, record__card__startswith="d:",
                                          record__level=SWEET, author_id__in=slots)
               .select_related("record").order_by("pk"))
    return answers, slots


def _zone(couple):
    from . import days

    try:
        return zoneinfo.ZoneInfo(days.space_zone(couple))
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return zoneinfo.ZoneInfo("UTC")


def _card(saved, slots, zone):
    answer = crypto.decrypt(saved.body)
    question = crypto.decrypt(saved.record.question)
    if answer is None or question is None or not SHORTEST <= len(answer.strip()) <= LONGEST:
        return None
    day = timezone.localtime(saved.record.revealed_at, zone)
    return {"key": f"{KEY}:{saved.pk}", "round": ROUND, "author": str(slots[saved.author_id]),
            "difficulty": "medium", "category": CATEGORY, "text": question, "date": f"{day.day} {day:%b}",
            "answer": answer, "options": []}


def cards(couple):
    """Every Daily answer in this space that may be a question now."""
    answers, slots = _answers(couple)
    zone = _zone(couple)
    return [card for card in (_card(saved, slots, zone) for saved in answers) if card]


def card(couple, key):
    """One of them by its key ("wd:<saved answer>"), if it may still be used."""
    kind, _, pk = (key or "").partition(":")
    if kind != KEY or not pk.isdigit():
        return None
    answers, slots = _answers(couple)
    saved = answers.filter(pk=pk).first()
    return _card(saved, slots, _zone(couple)) if saved else None
