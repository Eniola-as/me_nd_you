"""What two people like to be asked (docs/EXPANSION_PLAN.md §7, layers 1 and
2). Each member may say, privately, whether they're talking or together,
which topics they'd like more of and which they'd rather not have now. All
optional, changed any time, never shown to the other member.

What the space does with it:
- A stage counts only when both picked the same one. Otherwise nobody is
  told anything and only questions for any stage are asked.
- "Not now" from either member takes the topic out for both, silently.
- "More of" from either makes a topic likelier, never certain.

It chooses the Daily Question and leaves "not now" topics out of Questions.
Nothing here reads answers or chat, and nothing leaves the server."""

from django.db import transaction

from couples.models import FRIENDS, Membership
from game.models import ANY_STAGE

STAGES = dict(Membership.STAGES)
MORE_WEIGHT = 3  # A topic asked for is this many times likelier.

# Topic -> (label, the question bank's categories, for friends spaces too).
TOPICS = {
    "fun": ("Fun and silly", ("icebreaker", "novelty", "agree_disagree", "hot_take_dating", "hot_take_friendship",
                              "escalating"), True),
    "you": ("Getting to know you", ("about_me", "love_map_now", "friendship", "talking_stage"), True),
    "past": ("Memories and childhood", ("love_map_history", "our_story"), True),
    "good": ("Good news and thank-yous", ("good_news_gratitude", "fondness"), True),
    "future": ("Dreams and plans", ("dreams_values", "shared_meaning"), True),
    "flirty": ("Flirty", ("flirty", "touch"), False),
    "deep": ("Deep talk", ("deep", "deep_us", "turning_toward"), True),
    "repair": ("Working things out", ("conflict_repair",), False),
}


# Questions, light to deep: a choice for the two of them, made on the page.
# A question with no topic of its own comes only with "Any".
DEPTHS = {
    "light": ("Light", ("icebreaker", "novelty", "agree_disagree", "hot_take_dating", "hot_take_friendship",
                        "escalating", "flirty")),
    "personal": ("Personal", ("about_me", "love_map_now", "love_map_history", "friendship", "talking_stage",
                              "our_story", "good_news_gratitude", "fondness", "touch")),
    "deep": ("Deep", ("deep", "deep_us", "dreams_values", "shared_meaning", "conflict_repair", "turning_toward")),
}


def topics_for(couple):
    """[(key, label)] a member of this space may choose from."""
    friends = couple.kind == FRIENDS
    return [(key, label) for key, (label, _, for_friends) in TOPICS.items() if for_friends or not friends]


def _keys(text):
    return [key for key in (text or "").split(",") if key in TOPICS]


def mine(membership):
    """This member's own answers, for their Settings only."""
    return {"stage": membership.stage, "more": _keys(membership.topics_more), "less": _keys(membership.topics_less),
            "answered": bool(membership.stage or membership.topics_more or membership.topics_less)}


def save(user, couple, stage, choices):
    """Keep this member's answers: `choices` is {topic: "more" | "less" | ""}.
    Questions follows at once when what's left out changes."""
    from couples.access import membership_in

    from .comfort import _refit_rooms

    membership = membership_in(user, couple)
    if membership is None:
        return
    couple = membership.couple
    allowed = [key for key, _ in topics_for(couple)]
    more = [key for key in allowed if choices.get(key) == "more"]
    less = [key for key in allowed if choices.get(key) == "less"]
    with transaction.atomic():
        # Lock order everywhere: memberships, then rooms.
        list(Membership.objects.active().select_for_update().filter(couple=couple).order_by("slot"))
        before = not_asked(couple)
        Membership.objects.filter(pk=membership.pk).update(
            stage=stage if stage in STAGES and couple.kind != FRIENDS else "",
            topics_more=",".join(more), topics_less=",".join(less))
        after = not_asked(couple)
        if before != after:
            _refit_rooms(couple, before={"without": before}, after={"without": after})


def _members(couple):
    return list(Membership.objects.active().filter(couple_id=getattr(couple, "pk", couple))
                .values_list("stage", "topics_more", "topics_less"))


def stages(couple):
    """The question stages this space may be asked: any, and the stage both
    members picked, if it's the same one."""
    picked = {stage for stage, _, _ in _members(couple)}
    return [ANY_STAGE, *(picked if len(picked) == 1 and picked != {""} else [])]


def left_out(couple):
    """The categories either member doesn't want now."""
    return frozenset(category for _, _, less in _members(couple) for key in _keys(less) for category in TOPICS[key][1])


STAGE = "stage:"


def not_asked(couple):
    """What Questions leaves out: the categories nobody wants now, and, once
    both picked the same stage, the other stages' questions ("stage:<x>")."""
    asked = stages(couple)
    others = {f"{STAGE}{stage}" for stage in STAGES if stage not in asked} if len(asked) > 1 else set()
    return left_out(couple) | others


def wanted(couple):
    """The categories either member would like more of (and neither left out)."""
    more = {category for _, more, _ in _members(couple) for key in _keys(more) for category in TOPICS[key][1]}
    return more - left_out(couple)
