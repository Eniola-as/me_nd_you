"""Game types: pure functions over a JSON-serialisable state.

A game type never touches the database or the network. The service layer
(play.services) loads the room, checks who is acting, calls the game type,
and stores the result in one transaction.
"""

import random
import re

from chat.reaction_emoji import is_single_emoji
from game.card_types import CHALLENGE, QUESTION, WOULD, card_type
from game.truth_or_dare import DARE, TRUTH, display_text


class ActionInvalid(Exception):
    """The action isn't allowed in the current state, or its input is bad."""


class CardSource:
    """Cards available to a deck: `all()` for building one, `get(key)` to
    show one. Tests pass a plain list; the service passes a database-backed
    source (play.cards.DatabaseCards)."""

    def __init__(self, cards):
        self._cards = list(cards)
        self._by_key = {card["key"]: card for card in self._cards}

    def all(self):
        return self._cards

    def get(self, key):
        return self._by_key.get(key)


def as_source(cards):
    return cards if hasattr(cards, "get") and hasattr(cards, "all") else CardSource(cards)


def new_seed():
    return random.SystemRandom().randrange(1, 10**9)


def _refit(keys, allowed, new, rng):
    """`keys` without those no longer allowed, plus `new` keys at random
    places (the comfort level changed; play.comfort)."""
    kept = [key for key in keys if key in allowed]
    for key in new:
        kept.insert(rng.randint(0, len(kept)), key)
    return kept


class QuestionsGame:
    """A shared shuffled deck: Next shows the next card, Reset reshuffles.
    The base of the other games; today no mode plays it on its own (a
    couple's earlier Spicy Only deck is kept as it was)."""

    key = "questions"
    # Every mode but Mixed, which plays MixedGame (owner, 2026-11-26).
    variants = {"questions", "truth", "challenge", "spicy", "would"}
    shows_names = False

    def start(self, cards, seed):
        source = as_source(cards)
        deck = [card["key"] for card in source.all()]
        random.Random(seed).shuffle(deck)
        return {
            "deck": deck,
            "position": 0,
            "seed": seed,
            "finished": not deck,
            "current": self._card(source, deck[0]) if deck else None,
        }

    def apply(self, state, action, actor_slot, cards, payload=None, seed=None):
        if action == "next":
            return self._next(state, cards)
        if action == "reset":
            return self.start(cards, seed if seed is not None else new_seed())
        raise ActionInvalid("Unknown action.")

    def insert_card(self, state, card, seed):
        """Add a new card at a random position after the current one, once."""
        if card["key"] in state["deck"]:
            return state
        deck = list(state["deck"])
        start = min(state["position"] + 1, len(deck))
        deck.insert(random.Random(seed).randint(start, len(deck)), card["key"])
        new = dict(state, deck=deck)
        if state["finished"]:
            new.update(finished=False, current=card, position=deck.index(card["key"]))
        return new

    def refit(self, state, cards, seed, added=()):
        """The couple's comfort level changed: `cards` is everything they may
        now see, `added` the cards that only the new level allows. Cards no
        longer allowed leave the deck, including the one on screen (the next
        allowed card replaces it); added cards join the unplayed part at
        random places. Played cards stay played."""
        source = as_source(cards)
        allowed = {card["key"] for card in source.all()}
        deck, position = state["deck"], state["position"]
        new = [card["key"] for card in added if card["key"] not in deck]
        past = deck[:position]  # Played: only keys, never shown again.
        current = state["current"] if not state["finished"] else None
        keep_current = current is not None and current["key"] in allowed
        future = _refit(deck[position + 1:] if current is not None else deck[position:], allowed, new,
                        random.Random(seed))
        upcoming = ([current["key"]] if keep_current else []) + future
        new_state = dict(state, deck=past + upcoming, position=len(past), finished=not upcoming)
        if keep_current:
            return new_state
        new_state["current"] = self._card(source, upcoming[0]) if upcoming else None
        return self._card_replaced(new_state)

    @staticmethod
    def _card_replaced(state):
        """What else goes when the card on screen is replaced."""
        return state

    def view(self, state, viewer_slot):
        """What a player may see. The deck order stays on the server."""
        total = len(state["deck"])
        return {
            "current": state["current"],
            "position": state["position"],
            "remaining": max(total - state["position"] - 1, 0),
            "total": total,
            "finished": state["finished"],
        }

    def _next(self, state, cards):
        if state["finished"]:
            raise ActionInvalid("There are no more cards. Reset to start again.")
        position = state["position"] + 1
        new = dict(state, position=position)
        if position >= len(state["deck"]):
            new.update(finished=True, current=None)
        else:
            new["current"] = self._card(as_source(cards), state["deck"][position])
        return new

    @staticmethod
    def _card(source, key):
        # A card deleted after the deck was built still shows something.
        return source.get(key) or {"key": key, "text": "(This question was removed.)", "mode": "", "custom": False}


class _AtDepth:
    """A card source with only one depth's cards in its deck."""

    def __init__(self, source, depth):
        keys = source.at_depth(depth)
        self._cards = [card for card in source.all() if card["key"] in keys]
        self.get = source.get

    def all(self):
        return self._cards


class AnswerRevealGame(QuestionsGame):
    """Questions and Spicy Only. Each partner may answer the card privately;
    neither answer is sent to the other until both have answered. Answering
    is optional: Next works at any time. Next, Reset and closing the couple
    delete the card's answers, revealed or not, so none are kept.

    Next keeps the previous card's text (never its answers) so it can be
    looked back at; Reset forgets it. "seen" records that a player has
    looked at the revealed answers, so Next can warn the partner first."""

    key = "answer_reveal"
    variants = {"questions", "spicy"}
    shows_names = True  # "<name> has answered".
    MAX_ANSWER = 500
    # Light, Personal or Deep (play.taste.DEPTHS), chosen by either of them
    # for both, in Questions only (2026-12-24). "" is every question.
    DEPTHS = ("", "light", "personal", "deep")

    @staticmethod
    def _source(cards, depth):
        source = as_source(cards)
        return _AtDepth(source, depth) if depth and hasattr(source, "at_depth") else source

    def _set_depth(self, state, payload, cards, seed):
        """The questions not yet played become this depth's; the one on
        screen stays if it fits. Nothing played comes back."""
        depth = payload.get("depth")
        if depth not in self.DEPTHS or not hasattr(as_source(cards), "at_depth") or as_source(cards).mode != "questions":
            raise ActionInvalid("Pick Any, Light, Personal or Deep.")
        if depth == state.get("depth", ""):
            return state
        source = self._source(cards, depth)
        played = set(state["deck"][:state["position"]])
        current = state["current"] if not state["finished"] else None
        rest = [card["key"] for card in source.all() if card["key"] not in played]
        keep = current is not None and current["key"] in rest
        if keep:
            rest.remove(current["key"])
        random.Random(seed).shuffle(rest)
        upcoming = ([current["key"]] if keep else []) + rest
        past = state["deck"][:state["position"]]
        new = dict(state, depth=depth, deck=past + upcoming, position=len(past), finished=not upcoming)
        if keep:
            return new
        new["current"] = self._card(source, upcoming[0]) if upcoming else None
        return self.forget_answers(new)

    def start(self, cards, seed):
        return dict(super().start(cards, seed), phase="answering", answers={}, reactions={}, previous=None,
                    seen=[])

    def apply(self, state, action, actor_slot, cards, payload=None, seed=None):
        if action == "answer":
            return self._answer(state, actor_slot, payload or {})
        if action == "react":
            return self._react(state, actor_slot, payload or {})
        if action == "seen":
            return self._seen(state, actor_slot, payload or {})
        if action == "depth":
            return self._set_depth(state, payload or {}, cards, seed if seed is not None else new_seed())
        if action == "reset" and state.get("depth"):  # Starting again keeps the depth.
            depth = state["depth"]
            return dict(self.start(self._source(cards, depth), seed if seed is not None else new_seed()), depth=depth)
        if action == "next":
            current = state["current"]
            previous = {"key": current["key"], "text": current["text"]} if current else state.get("previous")
            return dict(self.forget_answers(super()._next(state, cards)), previous=previous)
        return super().apply(state, action, actor_slot, cards, payload, seed)

    def view(self, state, viewer_slot):
        mine, theirs = str(viewer_slot), str(3 - viewer_slot)
        revealed = state["phase"] == "revealed"
        return dict(
            super().view(state, viewer_slot),
            phase=state["phase"],
            depth=state.get("depth", ""),
            my_answer=state["answers"].get(mine),
            partner_answered=theirs in state["answers"],
            # Only once both have answered; before that it is never sent.
            partner_answer=state["answers"].get(theirs) if revealed else None,
            # Whether the partner has looked at the revealed answers yet.
            partner_seen=revealed and int(theirs) in state.get("seen", []),
            reactions=self._reactions_view(state, mine, theirs),
            previous=state.get("previous"),
        )

    @staticmethod
    def forget_answers(state):
        # "saved" links the card to its record in the answer history (play.history).
        kept = {key: value for key, value in state.items() if key != "saved"}
        return dict(kept, answers={}, phase="answering", reactions={}, seen=[])

    def refit(self, state, cards, seed, added=()):
        source = self._source(cards, state.get("depth", ""))
        if state.get("depth"):
            here = {card["key"] for card in source.all()}
            added = [card for card in added if card["key"] in here]
        new = super().refit(state, source, seed, added)
        previous = state.get("previous")
        if previous and as_source(cards).get(previous["key"]) is None:
            new["previous"] = None  # Its text is above the level now.
        return new

    def _card_replaced(self, state):
        return self.forget_answers(state)

    @staticmethod
    def _seen(state, actor_slot, payload):
        if state["phase"] != "revealed" or state["current"] is None:
            raise ActionInvalid("There are no revealed answers to see.")
        if payload.get("card") != state["current"]["key"]:
            raise ActionInvalid("That card has moved on.")
        seen = state.get("seen", [])
        return state if actor_slot in seen else dict(state, seen=sorted(seen + [actor_slot]))

    @staticmethod
    def _reactions_view(state, mine, theirs):
        """{answer: {who: emoji}} from this viewer's side; only revealed
        answers can have reactions."""
        reactions = state.get("reactions", {})
        on_mine, on_theirs = reactions.get(mine, {}), reactions.get(theirs, {})
        return {
            "mine": {"me": on_mine.get(mine), "partner": on_mine.get(theirs)},
            "partner": {"me": on_theirs.get(mine), "partner": on_theirs.get(theirs)},
        }

    def _react(self, state, actor_slot, payload):
        """One emoji per person per revealed answer; null removes it."""
        if state["phase"] != "revealed" or state["current"] is None:
            raise ActionInvalid("You can react once both answers are revealed.")
        if payload.get("card") != state["current"]["key"]:
            raise ActionInvalid("That card has moved on.")
        target = {"mine": actor_slot, "partner": 3 - actor_slot}.get(payload.get("target"))
        emoji = payload.get("emoji")
        if target is None or (emoji is not None and not is_single_emoji(emoji)):
            raise ActionInvalid("Pick a single emoji.")
        reactions = {owner: dict(by) for owner, by in state.get("reactions", {}).items()}
        on_answer = reactions.setdefault(str(target), {})
        if emoji is None:
            on_answer.pop(str(actor_slot), None)
        else:
            on_answer[str(actor_slot)] = emoji
        return dict(state, reactions=reactions)

    def _answer(self, state, actor_slot, payload):
        if state["finished"] or state["current"] is None:
            raise ActionInvalid("There's no card to answer.")
        if payload.get("card") != state["current"]["key"]:
            # Sent for a card that has moved on (the partner pressed Next).
            raise ActionInvalid("That card has moved on.")
        if state["phase"] != "answering":
            raise ActionInvalid("Answers are already revealed.")
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > self.MAX_ANSWER:
            raise ActionInvalid(f"Answers need 1 to {self.MAX_ANSWER} characters.")
        answers = dict(state["answers"], **{str(actor_slot): text.strip()})
        phase = "revealed" if len(answers) == 2 else "answering"
        return dict(state, answers=answers, phase=phase)


def split_options(text):
    """The two options of "Would you rather A or B?", or None when that isn't
    certain: then the page offers "Option A" and "Option B" next to the full
    question. ", or" wins (an option may contain "or"); otherwise exactly one
    "or" is needed."""
    match = re.match(r"^\s*would you rather\s+(.+?)\s*\?*\s*$", text or "", re.IGNORECASE)
    if not match:
        return None
    body = match.group(1)
    for separator in (", or ", " or "):
        parts = body.split(separator)
        if len(parts) == 2:
            options = [part.strip(" ,") for part in parts]
            if all(options):
                return [option[0].upper() + option[1:] for option in options]
            return None
        if len(parts) > 2:
            return None
    return None


class PickRevealGame(QuestionsGame):
    """Would You Rather. Each partner privately picks A or B; neither pick is
    sent to the other until both have picked, then both are revealed. A pick
    can change until the reveal. Picking is optional: Next works at any time.
    A pick may carry a guess at the partner's (2026-12-24): as private as the
    picks, and `knows` counts how often each player guessed right, until the
    deck is started again.
    Next, Reset and closing the couple delete the picks, so none are kept."""

    key = "pick_reveal"
    variants = {"would"}
    shows_names = True  # "<name> has picked".
    CHOICES = ("a", "b")

    def start(self, cards, seed):
        return dict(super().start(cards, seed), phase="picking", picks={}, guesses={}, knows={})

    def apply(self, state, action, actor_slot, cards, payload=None, seed=None):
        if action == "pick":
            return self._pick(state, actor_slot, payload or {})
        if action == "next":
            return self.forget_answers(super()._next(state, cards))
        return super().apply(state, action, actor_slot, cards, payload, seed)

    def view(self, state, viewer_slot):
        mine, theirs = str(viewer_slot), str(3 - viewer_slot)
        revealed = state["phase"] == "revealed"
        current = state["current"]
        return dict(
            super().view(state, viewer_slot),
            phase=state["phase"],
            options=split_options(current["text"]) if current else None,
            my_pick=state["picks"].get(mine),
            partner_picked=theirs in state["picks"],
            # Only once both have picked; before that it is never sent.
            partner_pick=state["picks"].get(theirs) if revealed else None,
            my_guess=state.get("guesses", {}).get(mine),  # A game opened before guesses has none.
            partner_guess=state.get("guesses", {}).get(theirs) if revealed else None,
            knows={"mine": state.get("knows", {}).get(mine, [0, 0]), "partner": state.get("knows", {}).get(theirs, [0, 0])},
        )

    @staticmethod
    def forget_answers(state):
        """Called on Next and when the couple closes (as for answers)."""
        return dict(state, picks={}, guesses={}, phase="picking")

    def _card_replaced(self, state):
        return self.forget_answers(state)

    def _pick(self, state, actor_slot, payload):
        if state["finished"] or state["current"] is None:
            raise ActionInvalid("There's no card to pick on.")
        if payload.get("card") != state["current"]["key"]:
            raise ActionInvalid("That card has moved on.")
        if state["phase"] != "picking":
            raise ActionInvalid("The picks are already revealed.")
        choice = payload.get("choice")
        if choice not in self.CHOICES:
            raise ActionInvalid("Pick A or B.")
        guess = payload.get("guess")
        if guess is not None and guess not in self.CHOICES:
            raise ActionInvalid("Guess A or B.")
        me = str(actor_slot)
        picks = dict(state["picks"], **{me: choice})
        guesses = {slot: g for slot, g in {**state.get("guesses", {}), me: guess}.items() if g}
        knows = dict(state.get("knows", {}))
        if len(picks) == 2:
            for slot, guessed in guesses.items():
                right, total = knows.get(slot, [0, 0])
                knows[slot] = [right + (picks["2" if slot == "1" else "1"] == guessed), total + 1]
        return dict(state, picks=picks, guesses=guesses, knows=knows,
                    phase="revealed" if len(picks) == 2 else "picking")


class DoneFlow:
    """Dares and challenges (owner, 2026-11-26): the player taps Done, the
    partner answers "Yes, they did it" or "Not yet", and "Not yet" sends it
    back. Kept only while the card is on screen, so absent until then.
    Nothing waits on it: the next card can always be drawn."""

    VERDICTS = {"yes": "confirmed", "not_yet": "not_yet"}

    @staticmethod
    def _doable(card):
        return card_type(card) in (DARE, CHALLENGE)

    def _done(self, state, actor_slot, payload):
        current = self._own_card(state, payload)
        if not self._doable(current):
            raise ActionInvalid("Only dares and challenges are marked done.")
        if state["drawn_by"] != actor_slot:
            raise ActionInvalid("Only the player whose card it is can mark it done.")
        if state.get("done") == "claimed":
            raise ActionInvalid("Waiting for your partner to confirm.")
        if state.get("done") == "confirmed":
            raise ActionInvalid("Your partner already confirmed it.")
        return dict(state, done="claimed")

    def _confirm(self, state, actor_slot, payload):
        self._own_card(state, payload)
        if state["drawn_by"] == actor_slot:
            raise ActionInvalid("Your partner confirms this one.")
        if state.get("done") != "claimed":
            raise ActionInvalid("There's nothing to confirm yet.")
        verdict = payload.get("verdict")
        if not isinstance(verdict, str) or verdict not in self.VERDICTS:
            raise ActionInvalid("Choose yes or not yet.")
        return dict(state, done=self.VERDICTS[verdict])

    @staticmethod
    def _check_skip(state):
        if state.get("done") == "confirmed":
            raise ActionInvalid("It's done: your partner confirmed it.")

    @staticmethod
    def _own_card(state, payload):
        """The card on screen, if the action names it."""
        current = state["current"]
        if current is None:
            raise ActionInvalid("There's no card to answer.")
        if payload.get("card") != current["key"]:
            raise ActionInvalid("That card has moved on.")
        return current

    @classmethod
    def forget_answers(cls, state):
        """What belongs to the card on screen goes: called when the card
        moves on, the mode is left and the couple closes."""
        return {key: value for key, value in state.items() if key not in cls.ANSWER_KEYS}


class TruthOrDareGame(DoneFlow):
    """Turn-based Truth or Dare. The player whose turn it is picks Truth or
    Dare; the server draws the next card from that pool and the turn passes
    to the partner. The player whose card is up may skip it as often as they
    like: they get the next card of the same kind, the turn stays as it is,
    and the skipped card goes to the bottom of its pool. The first turn is
    random (from the seed). Reset starts again with full pools."""

    key = "truth_or_dare"
    variants = {"truth"}  # The Truth or Dare mode's questions.
    shows_names = True  # The turn banner names the partner.
    POOLS = {TRUTH: "truths", DARE: "dares"}
    MAX_ANSWER = 500
    # A truth's answer and its reactions, and a dare's Done (owner,
    # 2026-11-26): kept only while the card is on screen.
    ANSWER_KEYS = ("response", "response_reactions", "done")

    def start(self, cards, seed):
        rng = random.Random(seed)
        pools = {kind: [card["key"] for card in as_source(cards).all() if card.get("kind") == kind]
                 for kind in self.POOLS}
        for keys in pools.values():
            rng.shuffle(keys)
        first = rng.choice([1, 2])
        return {
            "truths": pools[TRUTH],
            "dares": pools[DARE],
            "turn": first,
            "first_turn": first,
            "current": None,
            "drawn_by": None,
            "draws": 0,
            "seed": seed,
            "finished": not (pools[TRUTH] or pools[DARE]),
        }

    def apply(self, state, action, actor_slot, cards, payload=None, seed=None):
        if action == "choose":
            return self._choose(state, actor_slot, cards, (payload or {}).get("kind"))
        if action == "skip":
            return self._skip(state, actor_slot, cards)
        if action == "respond":
            return self._respond(state, actor_slot, payload or {})
        if action == "react":
            return self._react(state, actor_slot, payload or {})
        if action == "done":
            return self._done(state, actor_slot, payload or {})
        if action == "confirm":
            return self._confirm(state, actor_slot, payload or {})
        if action == "reset":
            return self.start(cards, seed if seed is not None else new_seed())
        raise ActionInvalid("Unknown action.")

    @staticmethod
    def truth_view(state, viewer_slot):
        """The truth's answer (typed, seen by both at once, or out loud) and
        the reactions to it, from this viewer's side."""
        response, reactions = state.get("response"), state.get("response_reactions", {})
        return {
            "response": dict(response, by_you=state["drawn_by"] == viewer_slot) if response else None,
            "reactions": {"me": reactions.get(str(viewer_slot)), "partner": reactions.get(str(3 - viewer_slot))},
        }

    def _respond(self, state, actor_slot, payload):
        """The player answers their truth for the partner, once: typed (seen
        at once) or said out loud."""
        current = self._own_card(state, payload)
        if current["kind"] != TRUTH:
            raise ActionInvalid("Only truths are answered.")
        if state["drawn_by"] != actor_slot:
            raise ActionInvalid("Only the player whose truth it is can answer it.")
        if state.get("response"):
            raise ActionInvalid("You've already answered this one.")
        if payload.get("aloud") is True:
            return dict(state, response={"text": None, "aloud": True})
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > self.MAX_ANSWER:
            raise ActionInvalid(f"Answers need 1 to {self.MAX_ANSWER} characters.")
        return dict(state, response={"text": text.strip(), "aloud": False})

    def _react(self, state, actor_slot, payload):
        """One emoji each on a typed answer; null removes it."""
        self._own_card(state, payload)
        if not (state.get("response") or {}).get("text"):
            raise ActionInvalid("You can react once a typed answer is there.")
        emoji = payload.get("emoji")
        if emoji is not None and not is_single_emoji(emoji):
            raise ActionInvalid("Pick a single emoji.")
        reactions = dict(state.get("response_reactions", {}))
        if emoji is None:
            reactions.pop(str(actor_slot), None)
        else:
            reactions[str(actor_slot)] = emoji
        return dict(state, response_reactions=reactions)

    def insert_card(self, state, card, seed):
        """Add a new card to its own pool, at a random place, once."""
        pool = self.POOLS.get(card.get("kind"))
        current = state["current"] or {}
        if pool is None or card["key"] in state[pool] or current.get("key") == card["key"]:
            return state
        keys = list(state[pool])
        keys.insert(random.Random(seed).randint(0, len(keys)), card["key"])
        return dict(state, **{pool: keys}, finished=False)

    def refit(self, state, cards, seed, added=()):
        """The comfort level changed (see QuestionsGame.refit): each pool
        loses the cards no longer allowed and gains the added ones of its
        kind; a card on screen that isn't allowed is replaced by the next of
        its kind, and the turn stays as it is. Drawn cards stay drawn."""
        rng = random.Random(seed)
        allowed = {card["key"] for card in as_source(cards).all()}
        current = state["current"]
        held = set(state["truths"]) | set(state["dares"]) | ({current["key"]} if current else set())
        new_state = dict(state)
        for kind, pool in self.POOLS.items():
            new = [card["key"] for card in added if card.get("kind") == kind and card["key"] not in held]
            new_state[pool] = _refit(state[pool], allowed, new, rng)
        if current is not None and current["key"] not in allowed:
            pool = self.POOLS[current["kind"]]
            keys = list(new_state[pool])
            if keys:
                new_state[pool] = keys[1:]
                new_state["current"] = self._card(cards, keys[0], current["kind"])
            else:
                new_state.update(current=None, drawn_by=None)
            new_state = self.forget_answers(new_state)  # It went with its card.
        new_state["finished"] = not (new_state["truths"] or new_state["dares"])
        return new_state

    def view(self, state, viewer_slot):
        """What a player may see. Pool order stays on the server."""
        current = state["current"]
        if current:
            current = dict(current, text=display_text(current["text"]))
        truths, dares = len(state["truths"]), len(state["dares"])
        return {
            "current": current,
            **self.truth_view(state, viewer_slot),
            "done": state.get("done"),  # None, "claimed", "not_yet" or "confirmed".
            "your_turn": state["turn"] == viewer_slot,
            "first_turn_yours": state["first_turn"] == viewer_slot,
            "drawn_by_you": state["drawn_by"] == viewer_slot,
            "draws": state["draws"],
            "truths_left": truths,
            "dares_left": dares,
            "remaining": truths + dares,
            "finished": state["finished"],
        }

    def _choose(self, state, actor_slot, cards, kind):
        if kind not in self.POOLS:
            raise ActionInvalid("Choose Truth or Dare.")
        if actor_slot != state["turn"]:
            raise ActionInvalid("It's not your turn.")
        pool = self.POOLS[kind]
        if not state[pool]:
            raise ActionInvalid(f"No {pool} left.")
        keys = list(state[pool])
        drawn = keys.pop(0)
        # The partner may always draw, answered or not: the game never waits.
        new = dict(self.forget_answers(state), **{pool: keys}, current=self._card(cards, drawn, kind),
                   drawn_by=actor_slot, turn=3 - actor_slot, draws=state["draws"] + 1)
        new["finished"] = not (new["truths"] or new["dares"])
        return new

    def _skip(self, state, actor_slot, cards):
        current = state["current"]
        if current is None or state["drawn_by"] != actor_slot:
            raise ActionInvalid("Only the player whose card it is can skip it.")
        if state.get("response"):
            raise ActionInvalid("You've already answered this one.")
        self._check_skip(state)
        kind = current["kind"]
        pool = self.POOLS[kind]
        if not state[pool]:
            raise ActionInvalid(f"That was the last {kind}.")
        keys = list(state[pool]) + [current["key"]]  # Skipped card to the bottom.
        drawn = keys.pop(0)
        return dict(self.forget_answers(state), **{pool: keys}, current=self._card(cards, drawn, kind))

    @staticmethod
    def _card(cards, key, kind):
        card = as_source(cards).get(key) or {
            "key": key, "text": "(This question was removed.)", "mode": "truth", "custom": False,
        }
        return dict(card, kind=kind)


class ChallengeTurnsGame(DoneFlow):
    """Turn-based Challenges (owner, 2026-10-29). The player whose turn it is
    draws the next challenge and the turn passes to the partner. The player
    whose challenge is up may skip it as often as they like: they get the
    next one, the turn stays as it is, and the skipped one goes to the
    bottom of the pile. The first turn is random (from the seed)."""

    key = "challenge_turns"
    variants = {"challenge"}
    shows_names = True  # The turn banner names the partner.
    ANSWER_KEYS = ("done",)  # Kept only while the challenge is on screen.

    def start(self, cards, seed):
        rng = random.Random(seed)
        pile = [card["key"] for card in as_source(cards).all()]
        rng.shuffle(pile)
        first = rng.choice([1, 2])
        return {"pile": pile, "turn": first, "first_turn": first, "current": None, "drawn_by": None,
                "draws": 0, "seed": seed, "finished": not pile}

    def apply(self, state, action, actor_slot, cards, payload=None, seed=None):
        if action == "draw":
            return self._draw(state, actor_slot, cards)
        if action == "skip":
            return self._skip(state, actor_slot, cards)
        if action == "done":
            return self._done(state, actor_slot, payload or {})
        if action == "confirm":
            return self._confirm(state, actor_slot, payload or {})
        if action == "reset":
            return self.start(cards, seed if seed is not None else new_seed())
        raise ActionInvalid("Unknown action.")

    def insert_card(self, state, card, seed):
        """Add a new challenge to the pile, at a random place, once."""
        current = state["current"] or {}
        if card["key"] in state["pile"] or current.get("key") == card["key"]:
            return state
        pile = list(state["pile"])
        pile.insert(random.Random(seed).randint(0, len(pile)), card["key"])
        return dict(state, pile=pile, finished=False)

    def refit(self, state, cards, seed, added=()):
        """The comfort level changed (see QuestionsGame.refit): the pile
        loses the challenges no longer allowed and gains the added ones; a
        challenge on screen that isn't allowed is replaced by the next one,
        and the turn stays as it is. Drawn challenges stay drawn."""
        allowed = {card["key"] for card in as_source(cards).all()}
        current = state["current"]
        held = set(state["pile"]) | ({current["key"]} if current else set())
        new = [card["key"] for card in added if card["key"] not in held]
        pile = _refit(state["pile"], allowed, new, random.Random(seed))
        new_state = dict(state, pile=pile)
        if current is not None and current["key"] not in allowed:
            if pile:
                new_state.update(pile=pile[1:], current=self._card(cards, pile[0]))
            else:
                new_state.update(current=None, drawn_by=None)
            new_state = self.forget_answers(new_state)  # It went with its card.
        new_state["finished"] = not new_state["pile"]
        return new_state

    def view(self, state, viewer_slot):
        """What a player may see. The pile order stays on the server."""
        return {
            "current": state["current"],
            "your_turn": state["turn"] == viewer_slot,
            "first_turn_yours": state["first_turn"] == viewer_slot,
            "drawn_by_you": state["drawn_by"] == viewer_slot,
            "draws": state["draws"],
            "done": state.get("done"),  # None, "claimed", "not_yet" or "confirmed".
            "remaining": len(state["pile"]),
            "finished": state["finished"],
        }

    def _draw(self, state, actor_slot, cards):
        if actor_slot != state["turn"]:
            raise ActionInvalid("It's not your turn.")
        if not state["pile"]:
            raise ActionInvalid("No challenges left. Reset to play again.")
        pile = list(state["pile"])
        drawn = pile.pop(0)
        # Whoever's turn it is may draw, done or not: the game never waits.
        return dict(self.forget_answers(state), pile=pile, current=self._card(cards, drawn),
                    drawn_by=actor_slot, turn=3 - actor_slot, draws=state["draws"] + 1, finished=not pile)

    def _skip(self, state, actor_slot, cards):
        if state["current"] is None or state["drawn_by"] != actor_slot:
            raise ActionInvalid("Only the player whose challenge it is can skip it.")
        self._check_skip(state)
        pile = list(state["pile"]) + [state["current"]["key"]]  # Skipped one to the bottom.
        drawn = pile.pop(0)
        return dict(self.forget_answers(state), pile=pile, current=self._card(cards, drawn), finished=not pile)

    @staticmethod
    def _card(cards, key):
        return as_source(cards).get(key) or {
            "key": key, "text": "(This challenge was removed.)", "mode": "challenge", "custom": False,
        }


class MixedGame(DoneFlow, QuestionsGame):
    """Mixed Mode (owner, 2026-11-26): one shuffled deck of every mode's
    cards, each played its own mode's way, from stored data
    (game.card_types): a question is answered privately by both and
    revealed together, Would You Rather is picked by both and revealed
    together, a truth is answered by its player, and a dare or challenge is
    done by its player and confirmed by the partner.

    Truths, dares and challenges belong to one player at a time and
    alternate; the first goes to a random player. Questions and Would You
    Rather are for both and use up no turn. Either partner presses Next.
    Only a card's player can Skip it: it goes to the end of the deck and the
    same player gets the next truth, dare or challenge. What belongs to the
    card on screen goes when it moves on, as in each mode."""

    key = "mixed_turns"
    variants = {"mixed"}
    shows_names = True  # "Your truth", "<name>'s dare".
    TURN_TYPES = (TRUTH, DARE, CHALLENGE)
    ANSWER_KEYS = ("phase", "answers", "reactions", "seen", "picks", "guesses", "response", "response_reactions", "done")
    _PREFIX = re.compile(r"^\s*(truth|dare|challenge)\s*[:\-]\s*", re.IGNORECASE)

    def __init__(self):
        # Each card type's rules, from its own mode's game.
        self._answers, self._picks, self._truths = AnswerRevealGame(), PickRevealGame(), TruthOrDareGame()

    def start(self, cards, seed):
        first = random.Random(seed).choice([1, 2])
        return self._enter(dict(super().start(cards, seed), turn=first, first_turn=first))

    def apply(self, state, action, actor_slot, cards, payload=None, seed=None):
        payload = payload or {}
        if action == "next":
            return self._enter(self._next(state, cards))  # Dealing starts the card fresh.
        if action == "reset":
            return self.start(cards, seed if seed is not None else new_seed())
        if action == "skip":
            return self._skip(state, actor_slot, cards)
        if action == "done":
            return self._done(state, actor_slot, payload)
        if action == "confirm":
            return self._confirm(state, actor_slot, payload)
        kind = card_type(state["current"]) if state["current"] else None
        rules = {
            QUESTION: {"answer": self._answers._answer, "react": self._answers._react, "seen": self._answers._seen},
            WOULD: {"pick": self._picks._pick},
            TRUTH: {"respond": self._truths._respond, "react": self._truths._react},
        }
        rule = rules.get(kind, {}).get(action)
        if rule is None:
            raise ActionInvalid("This card isn't played that way." if kind else "There's no card to play.")
        return rule(state, actor_slot, payload)

    def forget_answers(self, state):
        """The card on screen starts fresh; it stays its player's."""
        return dict(self._strip(state), **self._fresh(state["current"]))

    def insert_card(self, state, card, seed):
        new = super().insert_card(state, card, seed)
        return self._enter(new) if state["finished"] and not new["finished"] else new

    def view(self, state, viewer_slot):
        current = state["current"]
        kind = card_type(current) if current else None
        shown = super().view(state, viewer_slot)
        prefix = self._PREFIX.match(current["text"]) if current else None
        if prefix:  # The card shows its kind itself, so not its prefix.
            shown["current"] = dict(current, text=current["text"][prefix.end():].strip() or current["text"])
        shown.update(type=kind, drawn_by_you=state.get("drawn_by") == viewer_slot,
                     for_both=state.get("drawn_by") is None)
        if kind == QUESTION:
            answers = self._answers.view(state, viewer_slot)
            shown.update({key: answers[key] for key in
                          ("phase", "my_answer", "partner_answered", "partner_answer", "partner_seen", "reactions")})
        elif kind == WOULD:
            picks = self._picks.view(state, viewer_slot)
            shown.update({key: picks[key] for key in ("phase", "options", "my_pick", "partner_picked", "partner_pick", "my_guess",
                                                     "partner_guess", "knows")})
        elif kind == TRUTH:
            shown.update(self._truths.truth_view(state, viewer_slot))
        elif kind in (DARE, CHALLENGE):
            shown["done"] = state.get("done")  # None, "claimed", "not_yet" or "confirmed".
        return shown

    def _enter(self, state):
        """Deal the card on screen: a truth, dare or challenge goes to the
        player whose turn it is, and the turn passes; every card starts
        fresh."""
        current = state["current"]
        new = dict(self._strip(state), drawn_by=None)
        if current is not None and card_type(current) in self.TURN_TYPES:
            new.update(drawn_by=state["turn"], turn=3 - state["turn"])
        return dict(new, **self._fresh(current))

    @staticmethod
    def _fresh(card):
        kind = card_type(card) if card else None
        if kind == QUESTION:
            return {"phase": "answering", "answers": {}, "reactions": {}, "seen": []}
        if kind == WOULD:
            return {"phase": "picking", "picks": {}}
        return {}

    def _strip(self, state):
        return {key: value for key, value in state.items() if key not in self.ANSWER_KEYS}

    def _skip(self, state, actor_slot, cards):
        current = state["current"]
        if current is None or state.get("drawn_by") != actor_slot:
            raise ActionInvalid("Only the player whose card it is can skip it.")
        if state.get("response"):
            raise ActionInvalid("You've already answered this one.")
        self._check_skip(state)
        deck, position = list(state["deck"]), state["position"]
        if position + 1 >= len(deck):
            raise ActionInvalid("That was the last card.")
        deck.append(deck.pop(position))  # To the end of the deck.
        # The same player gets the next truth, dare or challenge.
        return self._enter(dict(self._strip(state), deck=deck, turn=actor_slot,
                                current=self._card(as_source(cards), deck[position])))

    def _card_replaced(self, state):
        """A comfort change replaced the card on screen: its player gets the
        turn back, and the new card is dealt."""
        if state.get("drawn_by"):
            state = dict(state, turn=state["drawn_by"])
        return self._enter(state)


from .ayo import AyoGame  # noqa: E402 (it uses the helpers above)
from .draw_guess import DrawGuessGame  # noqa: E402
from .emoji_decoder import EmojiDecoderGame  # noqa: E402
from .two_truths import TwoTruthsGame  # noqa: E402
from .wavelength import WavelengthGame  # noqa: E402
from .who_knows import WhoKnowsGame  # noqa: E402

GAMES = {game.key: game for game in (QuestionsGame(), AnswerRevealGame(), PickRevealGame(), TruthOrDareGame(),
                                     ChallengeTurnsGame(), MixedGame(), EmojiDecoderGame(),
                                     WhoKnowsGame(), WavelengthGame(), TwoTruthsGame(), AyoGame(), DrawGuessGame())}


def get_game(key):
    try:
        return GAMES[key]
    except KeyError:
        raise ActionInvalid("Unknown game.") from None
