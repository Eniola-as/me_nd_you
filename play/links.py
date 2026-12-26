"""Links to a moment from a game, for anyone (owner, 2026-12-26, "share cards
people want to tap"): one real question, puzzle or drawing, played on the
spot with no account. After it comes the way in.

A link never carries a name, an answer, anything somebody typed, one of a
space's own questions, or anything Spicy: only cards from our own bank at
Sweet, and a drawing only when the person who drew it shares it
(SharedDrawing). The address holds which card it is, signed, so it can't be
turned into another one."""

import base64
import binascii
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.signing import Signer
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from game import drawing, wavelength
from game.card_types import QUESTION, WOULD, card_type
from game.emoji import accepted, normalise
from game.levels import SWEET
from game.models import DAILY, EXPLICIT, EmojiPuzzle, Question, WhoKnowsQuestion
from game.truth_or_dare import TRUTH
from game.wording import shown

from .games import get_game, split_options
from .models import GameRoom, SharedDrawing

KEPT = timedelta(days=30)  # A shared drawing.
MOST = 20  # Drawings one person may have up at a time.
TRIES = 3
SALT = "play.links"
# What a link may be for. Spicy Only is never shared.
MODES = ("questions", "would", "truth", "challenge", "mixed", "emoji", "who_knows", "wave", "truths", "ayo", "draw")
SIGNED = 12


class NotShareable(Exception):
    pass


def _sign(payload):
    return Signer(salt=SALT).signature(payload).replace("-", "").replace("_", "")[:SIGNED]


def token(*parts):
    payload = base64.urlsafe_b64encode("|".join(str(part) for part in parts).encode()).decode().rstrip("=")
    return f"{payload}.{_sign(payload)}"


def _parts(given):
    payload, _, signature = given.partition(".")
    if not signature or not constant_time_compare(signature, _sign(payload)):
        return None
    try:
        return base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode().split("|")
    except (binascii.Error, UnicodeDecodeError):
        return None


# --- Reading a link ---

def _question(pk):
    """A bank question anyone may see and answer: at Sweet, not a dare, and
    not one of the Daily's."""
    question = Question.objects.filter(pk=pk, level=SWEET).exclude(mode=DAILY).exclude(category=EXPLICIT).first()
    card = question and {"text": shown(question.text), "mode": question.mode, "kind": question.kind}
    return card if card and card_type(card) in (QUESTION, WOULD, TRUTH) else None


def read(given):
    """What a link shows: {kind, mode, …}, or None when it's not one of ours
    or what it showed has gone. `kind` is how it's played: "ask" (type an
    answer), "pick" (choose one), "guess" (we say if it's right) or "game"."""
    parts = _parts(given)
    if not parts:
        return None
    what, *rest = parts
    if what == "wave" and len(rest) == 3:
        prompt = next((row for row in wavelength.prompts() if row["ref"] == rest[0]), None)
        return prompt and {"kind": "ask", "mode": "wave", "text": prompt["prompt"], "score": int(rest[1]), "of": int(rest[2])}
    if what == "card" and len(rest) == 2:
        card = _question(rest[0])
        options = split_options(card["text"]) if card and card_type(card) == WOULD else None
        if options:
            return {"kind": "pick", "mode": "would", "text": card["text"], "options": options, "split": rest[1] == "split"}
        return card and {"kind": "ask", "mode": card["mode"], "text": card["text"]}
    if what == "knows" and len(rest) == 1:
        question = WhoKnowsQuestion.objects.filter(pk=rest[0], active=True, level=SWEET).first()
        return question and {"kind": "pick", "mode": "who_knows", "text": question.text, "options": list(question.options)}
    if what == "emoji" and len(rest) == 1:
        puzzle = EmojiPuzzle.objects.filter(pk=rest[0], level=SWEET).first()
        return puzzle and {"kind": "guess", "mode": "emoji", "text": puzzle.emoji, "answer": puzzle.answer,
                           "accepts": accepted(puzzle.answer, puzzle.alternatives), "hint": puzzle.hint}
    if what == "drawn" and len(rest) == 1:
        shared = SharedDrawing.objects.filter(code=rest[0], created_at__gt=timezone.now() - KEPT, author__is_active=True).first()
        word = shared and next((row for row in drawing.words() if f"d:{row['ref']}" == shared.word), None)
        return word and {"kind": "guess", "mode": "draw", "strokes": shared.strokes, "answer": word["word"], "hint": "",
                         "accepts": accepted(word["word"], word["also"]), "letters": [len(part) for part in word["word"].split()],
                         "shared": shared}
    if what == "game" and len(rest) == 1 and rest[0] in MODES:
        return {"kind": "game", "mode": rest[0]}
    return None


def is_right(link, text):
    return normalise(text) in link["accepts"]


# --- Making one ---

def _room_state(couple, mode):
    from .modes import MODE_GAMES

    room = GameRoom.objects.filter(couple=couple, game=MODE_GAMES[mode], variant=mode, status=GameRoom.ACTIVE).first()
    return room and room.state


def make(membership, mode):
    """A link to what this member is looking at in a game: (token, words to
    send with it, whether it's a drawing of theirs)."""
    if mode not in MODES:
        raise NotShareable()
    couple, mine = membership.couple, str(membership.slot)
    state = _room_state(couple, mode)
    made = _MAKERS.get(mode, _card)(state, mine, membership.user) if state else None
    if made:
        return made
    return token("game", mode), GAME_WORDS[mode], False


def _wave(state, mine, user):
    seen = state["seen"][mine]
    if not seen:
        return None
    game = get_game("wavelength")
    prompt = state["prompts"][seen - 1]
    score = sum(1 for i in range(seen) if game._matched(state, i))
    say = f"We got {score} of {seen} so far 😭 Try this one with yours" if score * 2 < seen else f"{score} of {seen} so far 😌 Can you two beat that?"
    return token("wave", prompt["key"].removeprefix("p:"), score, seen), say, False


def _card(state, mine, user):
    card = state.get("current") or {}
    kind, _, pk = str(card.get("key", "")).partition(":")
    found = _question(pk) if kind == "q" and pk.isdigit() else None
    if not found:
        return None  # Finished, one of their own, or not at Sweet.
    if card_type(found) == WOULD:
        picks = state.get("picks") or {}
        split = state.get("phase") == "revealed" and len(picks) == 2 and len(set(picks.values())) == 2
        return token("card", pk, "split" if split else ""), "Settle this for us" if split else "You can only pick one", False
    return token("card", pk, ""), "Answer this one honestly 👀", False


def _knows(state, mine, user):
    keys = [result["key"] for result in state.get("results") or []] + [(state.get("current") or {}).get("key", "")]
    for key in reversed(keys):  # Never one made from a saved Daily answer.
        kind, _, pk = str(key).partition(":")
        if kind == "w" and pk.isdigit() and WhoKnowsQuestion.objects.filter(pk=pk, active=True, level=SWEET).exists():
            return token("knows", pk), "Would your person get this right about you?", False
    return None


def _emoji(state, mine, user):
    for result in reversed(state.get("results") or []):  # Only ones that are over.
        kind, _, pk = str(result.get("key", "")).partition(":")
        if kind == "e" and pk.isdigit() and EmojiPuzzle.objects.filter(pk=pk, level=SWEET).exists():
            return token("emoji", pk), "Can you decode this? 3 tries", False
    return None


def _drawing(state, mine, user):
    mine_now = [d for d in state["drawings"][mine] if d.get("strokes")]
    if not mine_now:
        return None
    latest = mine_now[-1]
    key = latest["word"]["key"]
    up = SharedDrawing.objects.filter(author=user, created_at__gt=timezone.now() - KEPT)
    shared = up.filter(word=key, strokes=latest["strokes"]).first()  # Pressed twice: the same link.
    if shared is None:
        if up.count() >= MOST:
            raise NotShareable("You have 20 drawings shared already. Take one down first.")
        shared = SharedDrawing.objects.create(code=secrets.token_urlsafe(8), author=user, word=key, strokes=latest["strokes"])
    return token("drawn", shared.code), "I drew this. What do you think it is? 3 tries", True


_MAKERS = {"wave": _wave, "draw": _drawing, "who_knows": _knows, "emoji": _emoji,
           "ayo": lambda *_: None, "truths": lambda *_: None}
GAME_WORDS = {
    "questions": "Try this with your person", "would": "Pick a side with your person", "truth": "Truth or dare? Try it with your person",
    "challenge": "I dare you two", "mixed": "Try this with your person", "emoji": "Can you two decode these?",
    "who_knows": "Does your person really know you?", "wave": "Do you two think alike?", "truths": "Can your person catch you lying?",
    "ayo": "Remember Ayo? Play it with your person", "draw": "Can your person guess your drawing?",
}
# Sent to the person whose turn it is, in the game you're both in.
NUDGES = {"ayo": "Oya, your move 👀", "truths": "Bet you can't catch my lie 👀", "draw": "I drew you something. Guess it 👀",
          "wave": "Your turn. Let's see if we match 👀"}


def address(given):
    return f"{settings.SITE_URL.rstrip('/')}/q/{given}/"


def turn_address(mode, space_id):
    return f"{settings.SITE_URL.rstrip('/')}/turn/{mode}/{space_id}/"


def take_down(user, code):
    return bool(SharedDrawing.objects.filter(author=user, code=code).delete()[0])


def delete_old(now=None):
    """Shared drawings past their 30 days (accounts.deletion.purge_due)."""
    return SharedDrawing.objects.filter(created_at__lte=(now or timezone.now()) - KEPT).delete()[0]
