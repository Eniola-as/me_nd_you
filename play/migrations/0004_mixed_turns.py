"""Mixed Mode plays each card its own mode's way (owner, 2026-11-26;
play.games.MixedGame). Existing Mixed rooms move from the shared deck
("questions") to "mixed_turns" and keep their deck and position. Each gets
a first turn from its seed, and the card on screen is dealt afresh: its
mode and kind are read again from the bank (Mixed kinds came in game 0013),
a truth, dare or challenge goes to the player whose turn it is, and a
question or Would You Rather starts with no answers or picks. Self-contained:
it doesn't import the game code, which may change later. Reversing moves
the rooms back and drops the new keys."""

import random

from django.db import migrations

TURN_KINDS = {"truth", "dare", "challenge"}
NEW_KEYS = ("turn", "first_turn", "drawn_by", "phase", "answers", "reactions", "seen", "picks", "response",
            "response_reactions", "done")


def _card_type(card):
    """As game.card_types.card_type, frozen here."""
    mode, kind = card.get("mode"), card.get("kind") or ""
    if mode in ("truth", "mixed") and kind in TURN_KINDS:
        return kind
    return {"questions": "question", "spicy": "question", "would": "would", "challenge": "challenge"}.get(
        mode, "question")


def _fresh_card(apps, card):
    """The card as the bank has it now (its mode and kind may be newer)."""
    kind, _, pk = (card.get("key") or "").partition(":")
    model = {"q": ("game", "Question"), "c": ("game", "CustomQuestion")}.get(kind)
    if model and pk.isdigit():
        row = apps.get_model(*model).objects.filter(pk=pk).values("mode", "kind").first()
        if row:
            return dict(card, **row)
    return card


def to_mixed_turns(apps, schema_editor):
    GameRoom = apps.get_model("play", "GameRoom")
    moved = 0
    for room in GameRoom.objects.filter(game="questions", variant="mixed"):
        state = dict(room.state)
        first = random.Random(state.get("seed", 0)).choice([1, 2])
        state.update(turn=first, first_turn=first, drawn_by=None)
        current = state.get("current")
        if current:
            current = state["current"] = _fresh_card(apps, current)
            kind = _card_type(current)
            if kind in TURN_KINDS:
                state.update(drawn_by=first, turn=3 - first)
            elif kind == "question":
                state.update(phase="answering", answers={}, reactions={}, seen=[])
            elif kind == "would":
                state.update(phase="picking", picks={})
        room.game, room.state = "mixed_turns", state
        room.save(update_fields=["game", "state"])
        moved += 1
    print(f"\n  Mixed rooms moved to the new Mixed game: {moved}.")


def to_shared_deck(apps, schema_editor):
    GameRoom = apps.get_model("play", "GameRoom")
    for room in GameRoom.objects.filter(game="mixed_turns", variant="mixed"):
        room.game = "questions"
        room.state = {key: value for key, value in room.state.items() if key not in NEW_KEYS}
        room.save(update_fields=["game", "state"])


class Migration(migrations.Migration):

    dependencies = [
        ("game", "0013_mixed_card_types"),
        ("play", "0003_answer_history"),
    ]

    operations = [
        migrations.RunPython(to_mixed_turns, to_shared_deck),
    ]
