"""Draw & Guess (owner, 2026-12-24): each player draws three words and the
other guesses them. Team up only: one score for the pair, out of six.

Live or in turns, like Two Truths and a Lie: each player moves at their own
pace, and may draw all three in one visit. For each drawing the server
offers three words, one of each difficulty. A drawing reaches the other
player once it's sent, and its word only once they've guessed it, run out
of tries or asked to be shown.

A guess is right when it's the word or another accepted answer, without
case, accents, punctuation or spaces. One letter out is "so close" and costs
no try. After HINT_AFTER tries the first letter shows.

A drawing is its pen strokes, not a picture: {"c": colour, "w": width,
"p": points}, each point four hex digits (x and y, 0 to 255). So it's small,
plays back the way it was drawn, and can't hold anything else.

Drawings and guesses stay in the state until the next game starts, a reset
or the space closing (forget_answers); whoever hasn't seen the end of a
finished game still gets it first (`last`). Pure functions."""

import random
import re

from game.emoji import accepted, normalise

from . import ActionInvalid, as_source, new_seed
from . import play_style as ps

CHOOSING, PLAYING, ROUND_OVER = "choosing", "playing", "round_over"
ROUNDS, OFFERS = 3, 3
TRIES, HINT_AFTER, CLOSE_FREE, MAX_CHARS = 6, 2, 6, 40
MAX_CLUE = 60  # A few words in place of a drawing.
COLOURS, WIDTHS, MAX_STROKES, MAX_POINTS = 7, 3, 300, 2_600
SLOTS = ps.SLOTS
ALL_SIX, FIRST_TRY = "all_six", "first_try"
_POINTS = re.compile(r"(?:[0-9a-f]{4})+\Z")


def _other(slot):
    return "2" if slot == "1" else "1"


def checked(strokes):
    """The strokes as they're kept, or ActionInvalid."""
    wrong = ActionInvalid("That drawing didn't come through. Try sending it again.")
    if not isinstance(strokes, list) or not strokes:
        raise ActionInvalid("Draw something first.")
    if len(strokes) > MAX_STROKES:
        raise ActionInvalid("That's a lot of lines. Undo a few and send it again.")
    kept, points = [], 0
    for stroke in strokes:
        if not isinstance(stroke, dict):
            raise wrong
        colour, width, path = stroke.get("c"), stroke.get("w"), stroke.get("p")
        if (type(colour) is not int or not 0 <= colour < COLOURS or type(width) is not int or not 0 <= width < WIDTHS
                or not isinstance(path, str) or len(path) > 4 * MAX_POINTS or not _POINTS.match(path)):
            raise wrong
        points += len(path) // 4
        kept.append({"c": colour, "w": width, "p": path})
    if points > MAX_POINTS:
        raise ActionInvalid("That's a lot of lines. Undo a few and send it again.")
    return kept


class DrawGuessGame:
    key = "draw_guess"
    variants = {"draw"}
    shows_names = True
    uses_clock = False
    default_style = ps.TEAM
    titles = ("Doodlers", "Sketch Partners", "Gallery Owners")
    badge_names = {ALL_SIX: "All six guessed", FIRST_TRY: "Got one first try"}
    rules = [
        "Pick one of three words and draw it. The other person guesses what it is.",
        "No letters or numbers in the drawing. Can't draw it? Write a clue instead, without the word.",
        "Six tries for each one. After two, the first letter shows. One letter out doesn't cost a try.",
        "Three drawings each and one score for the two of you. You'll both see the guesses at the end.",
        "Play together, or draw now and let them guess later.",
    ]

    @staticmethod
    def solved_count(results):
        return sum(1 for result in results if result["solved"])

    @classmethod
    def badges_earned(cls, results):
        return ({ALL_SIX} if cls.solved_count(results) == 2 * ROUNDS else set()) | (
            {FIRST_TRY} if any(result["solved"] and result["tries"] == 1 for result in results) else set())

    def start(self, cards, seed):
        return self._choosing(seed, [])

    @staticmethod
    def _choosing(seed, used):
        return {"seed": seed, "phase": CHOOSING, "style": ps.TEAM, "round": 1, "offers": {s: [] for s in SLOTS},
                "drawings": {s: [] for s in SLOTS}, "guesses": {s: [] for s in SLOTS}, "seen": {s: 0 for s in SLOTS},
                "used": used, "team": 0, "results": [], "round_scores": [], "last": None}

    def _game(self, state, source, seed):
        """Three words for each of the six drawings, one of each difficulty,
        none seen before in this space until every one has been."""
        rng, used = random.Random(seed), list(state["used"])
        piles = {}
        for card in sorted(source.all(), key=lambda card: card["key"]):
            piles.setdefault(card["difficulty"], []).append(card)
        offers = {slot: [[] for _ in range(ROUNDS)] for slot in SLOTS}
        for cards in piles.values():
            needed = min(len(cards), ROUNDS * len(SLOTS))
            fresh = [card for card in cards if card["key"] not in used]
            if len(fresh) < needed:
                keys = {card["key"] for card in cards}
                used, fresh = [key for key in used if key not in keys], cards
            picks = rng.sample(fresh, needed)
            used += [card["key"] for card in picks]
            for number, card in enumerate(picks):
                offers[SLOTS[number % 2]][number // 2].append(
                    {"key": card["key"], "text": card["text"], "also": card["also"]})
        return dict(self._choosing(seed, used), phase=PLAYING, offers=offers)

    def apply(self, state, action, actor_slot, cards=None, payload=None, seed=None, now=None, present=None):
        payload, slot = payload or {}, str(actor_slot)
        seed = seed if seed is not None else new_seed()
        if action == "reset":
            return self._choosing(seed, state["used"])
        last = self._to_look_through(state, slot)
        if last and action == "next" and last["seen"][slot] < ROUNDS:
            return dict(state, last=self._next(last, slot, payload))
        if last and action in ("next", "new_game"):  # They've seen how it ended.
            return dict(state, last=None)
        if (action == "start" and state["phase"] == CHOOSING) or (action == "new_game" and state["phase"] == ROUND_OVER):
            new = self._game(state, as_source(cards), seed)
            # The other person keeps the finished game until they've seen its end too.
            if state["phase"] != ROUND_OVER or not state["drawings"]["1"]:
                return new
            return dict(new, last={"for": _other(slot), **{key: value for key, value in state.items() if key != "last"}})
        if (state["phase"] == PLAYING and action in ("sketch", "guess", "show", "next")) or (
                state["phase"] == ROUND_OVER and action == "next"):
            return getattr(self, f"_{action}")(state, slot, payload)
        if action in ("start", "new_game", "sketch", "guess", "show", "next"):
            raise ActionInvalid("Not now.")
        raise ActionInvalid("Unknown action.")

    @staticmethod
    def _to_look_through(state, slot):
        """The finished game this player hasn't seen to its end, or None."""
        last = state.get("last")
        return last if last and last["for"] == slot else None

    def _sketch(self, state, slot, payload):
        mine = state["drawings"][slot]
        if len(mine) >= ROUNDS or payload.get("round") != len(mine):
            raise ActionInvalid("You've already sent that one.")
        word = next((offer for offer in state["offers"][slot][len(mine)] if offer["key"] == payload.get("word")), None)
        if word is None:
            raise ActionInvalid("Pick one of the three words.")
        if "clue" in payload:  # For anyone who can't draw it: a few words instead.
            sent = [*mine, {"word": word, "strokes": [], "clue": self._clue(payload["clue"], word)}]
        else:
            sent = [*mine, {"word": word, "strokes": checked(payload.get("strokes"))}]
        return dict(state, drawings={**state["drawings"], slot: sent})

    @staticmethod
    def _clue(text, word):
        if not isinstance(text, str) or not normalise(text) or len(text.strip()) > MAX_CLUE:
            raise ActionInvalid(f"Write a clue (up to {MAX_CLUE} characters).")
        said = normalise(text).replace(" ", "")
        if any(form.replace(" ", "") in said for form in accepted(word["text"], word["also"]) if form):
            raise ActionInvalid("Your clue has the word in it. Try another one.")
        return text.strip()

    @staticmethod
    def _over(guess):
        return guess["solved"] or guess["shown"] or sum(1 for t in guess["tries"] if not t["close"]) >= TRIES

    def _facing(self, state, slot):
        """The number of the drawing this player is guessing, or None: the
        first of the other's they haven't finished with."""
        number = sum(1 for guess in state["guesses"][slot] if self._over(guess))
        return number if number < len(state["drawings"][_other(slot)]) else None

    def _at(self, state, slot, payload):
        number = self._facing(state, slot)
        if number is None or payload.get("round") != number:
            raise ActionInvalid("That drawing is over.")
        mine = state["guesses"][slot]
        return number, mine[number] if number < len(mine) else {"tries": [], "solved": False, "shown": False}

    def _put(self, state, slot, number, guess):
        mine = [*state["guesses"][slot][:number], guess]
        new = dict(state, guesses={**state["guesses"], slot: mine})
        if not self._over(guess):
            return new
        new = dict(new, team=state["team"] + int(guess["solved"]), results=[*state["results"], {
            "guesser": slot, "round": number, "solved": guess["solved"], "tries": len(guess["tries"])}])
        if len(new["results"]) == 2 * ROUNDS:  # The last guess ends it: nobody waits on the other's Next.
            return dict(new, phase=ROUND_OVER, round_scores=[{"team": new["team"]}])
        return new

    def _guess(self, state, slot, payload):
        number, guess = self._at(state, slot, payload)
        text = payload.get("text")
        if not isinstance(text, str) or not normalise(text) or len(text.strip()) > MAX_CHARS:
            raise ActionInvalid(f"Type a guess (up to {MAX_CHARS} characters).")
        word = state["drawings"][_other(slot)][number]["word"]
        said, forms = normalise(text), accepted(word["text"], word["also"])
        if any(normalise(tried["text"]) == said for tried in guess["tries"]):
            raise ActionInvalid("You've tried that one.")
        solved = said in forms
        close = not solved and ps.is_close(said, forms) and sum(1 for t in guess["tries"] if t["close"]) < CLOSE_FREE
        tries = [*guess["tries"], {"text": text.strip(), "close": close}]
        return self._put(state, slot, number, dict(guess, tries=tries, solved=solved))

    def _show(self, state, slot, payload):
        number, guess = self._at(state, slot, payload)
        return self._put(state, slot, number, dict(guess, shown=True))

    def _next(self, state, slot, payload):
        seen = state["seen"][slot]
        finished = sum(1 for guess in state["guesses"][slot] if self._over(guess))
        if payload.get("round") != seen or seen >= finished:
            raise ActionInvalid("That drawing is over.")
        return dict(state, seen={**state["seen"], slot: seen + 1})

    def _drawing_view(self, state, slot, number, revealed):
        """One of the other's drawings, as the player guessing it sees it."""
        drawing = state["drawings"][_other(slot)][number]
        mine = state["guesses"][slot]
        guess = mine[number] if number < len(mine) else {"tries": [], "solved": False, "shown": False}
        word, used = drawing["word"]["text"], sum(1 for t in guess["tries"] if not t["close"])
        view = {"round": number, "strokes": drawing["strokes"], "clue": drawing.get("clue"), "tried": guess["tries"], "tries_left": TRIES - used,
                # Only the shape of the word, and its first letter once that's earned.
                "letters": [len(part) for part in word.split()], "first": word[0].upper() if used >= HINT_AFTER else None}
        if revealed:
            view.update(word=word, solved=guess["solved"])
        return view

    def view(self, state, viewer_slot):
        mine = str(viewer_slot)
        theirs = _other(mine)
        last = self._to_look_through(state, mine)
        if last:
            return dict(self.view(last, viewer_slot), last_game=True)
        written, seen, facing = len(state["drawings"][mine]), state["seen"][mine], self._facing(state, mine)
        finished = sum(1 for guess in state["guesses"][mine] if self._over(guess))
        view = {"phase": state["phase"], "rounds": ROUNDS, "total": 2 * ROUNDS, "rules": self.rules, "max_chars": MAX_CHARS,
                "limits": {"strokes": MAX_STROKES, "points": MAX_POINTS}, "screen": "choose", "number": 1, "current": None,
                "written": written, "can_write_ahead": False, "results": None, "new_best": False, "news": None,
                "partner_sent": len(state["drawings"][theirs]) > finished,
                # As far as this player has seen the game: their own finds, looked at.
                "score": sum(1 for guess in state["guesses"][mine][:seen] if guess["solved"]),
                "offers": [{"key": offer["key"], "text": offer["text"]} for offer in state["offers"][mine][written]]
                if state["phase"] == PLAYING and written < ROUNDS else []}
        if state["phase"] == CHOOSING:
            return view
        if state["phase"] == ROUND_OVER and seen >= ROUNDS:
            marks = state["round_scores"][-1]
            view.update(screen="end", number=ROUNDS, score=state["team"], stars=ps.stars(state["team"], 2 * ROUNDS),
                        new_best=bool(marks.get("new_best")), results=self._gallery(state, mine),
                        news={"badges": [self.badge_names[key] for key in marks.get("new_badges", [])],
                              "title": marks.get("new_title")} if marks.get("new_badges") or marks.get("new_title") else None)
        elif seen < finished:
            view.update(screen="reveal", number=seen + 1, current=self._drawing_view(state, mine, seen, revealed=True))
        elif written <= finished and written < ROUNDS:
            view.update(screen="write", number=written + 1)
        elif facing is not None:
            view.update(screen="guess", number=facing + 1, current=self._drawing_view(state, mine, facing, revealed=False))
        else:
            view.update(screen="waiting", number=min(finished + 1, ROUNDS), can_write_ahead=written < ROUNDS,
                        watching=self._watching(state, mine))
        return view

    @staticmethod
    def _watching(state, mine):
        """My drawing they're guessing now, or have just finished with, and
        what they've said: watching is half the fun."""
        theirs = state["guesses"][_other(mine)]
        if not theirs:
            return None
        number, guess = len(theirs) - 1, theirs[-1]
        drawing = state["drawings"][mine][number]
        return {"round": number, "word": drawing["word"]["text"], "strokes": drawing["strokes"], "clue": drawing.get("clue"),
                "tried": guess["tries"], "solved": guess["solved"], "shown": guess["shown"], "over": DrawGuessGame._over(guess)}

    @staticmethod
    def _gallery(state, mine):
        """Every drawing of the finished game with what was guessed."""
        return [{"yours": slot == mine, "word": drawing["word"]["text"], "strokes": drawing["strokes"],
                 "clue": drawing.get("clue"), "solved": state["guesses"][_other(slot)][number]["solved"],
                 "guesses": [t["text"] for t in state["guesses"][_other(slot)][number]["tries"]]}
                for slot in (mine, _other(mine)) for number, drawing in enumerate(state["drawings"][slot])]

    @staticmethod
    def forget_answers(state):
        if state["phase"] == PLAYING:
            return DrawGuessGame._choosing(state["seed"], state["used"])
        return dict(state, offers={s: [] for s in SLOTS}, drawings={s: [] for s in SLOTS}, guesses={s: [] for s in SLOTS},
                    last=None)

    def insert_card(self, state, card, seed):
        return state

    def refit(self, state, cards, seed, added=()):
        return state  # Every word suits every level.
