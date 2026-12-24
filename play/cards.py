"""Where a space's cards come from: the shared question bank plus the
space's own custom questions, at or below its comfort level. A friends
space gets only the bank questions marked for friends (game.audience), and
plays at Sweet."""

from functools import cached_property

from django.conf import settings
from django.db.models import Q

from game.audience import for_space
from game.levels import SPICY, allowed
from game.models import DAILY, CustomQuestion, Question
from game.wording import shown

from .comfort import EXPLICIT, couple_level, explicit_on
from .taste import DEPTHS, STAGE, not_asked


def card_for_question(question):
    custom = isinstance(question, CustomQuestion)
    return {
        "key": f"{'c' if custom else 'q'}:{question.pk}",
        "text": question.text if custom else shown(question.text),
        "mode": question.mode,
        "kind": question.kind,  # "truth" or "dare" in Truth or Dare, else "".
        "custom": custom,
    }


def _pk(couple):
    return getattr(couple, "pk", couple)


def _is_friends(couple):
    from couples.models import FRIENDS, Couple

    kind = getattr(couple, "kind", None)
    if kind is None:  # Given an id.
        kind = Couple.objects.filter(pk=couple).values_list("kind", flat=True).first()
    return kind == FRIENDS


class DatabaseCards:
    """The card source for one couple space and question mode. Only cards at
    or below the couple's level exist here, for building a deck and for
    showing one card: this is where every mode's level is enforced."""

    def __init__(self, couple, mode, level=None, explicit=None, without=None):
        self.couple, self.mode = couple, mode
        self._given = {"level": level, "explicit": explicit, "without": without}

    # What this space may be asked, looked up when a card is, since most
    # moves (an answer, a reaction, a pick) need no card at all.

    @cached_property
    def without(self):
        """Topics either member doesn't want now, and stages they aren't in
        (play.taste): out of Questions only; the other modes' have neither."""
        given = self._given["without"]
        return (not_asked(self.couple) if given is None else given) if self.mode == "questions" else frozenset()

    @cached_property
    def level(self):
        """The couple's level now, unless a level is given (play.comfort
        compares the cards of two levels when it changes)."""
        return self._given["level"] or couple_level(self.couple.pk)

    @cached_property
    def explicit(self):
        """Explicit questions: only while both have them on (play.comfort),
        unless given (compared the same way when a switch changes). The
        emergency off switch wins over everything (settings)."""
        if settings.EXPLICIT_QUESTIONS_OFF:
            return False
        given = self._given["explicit"]
        return explicit_on(_pk(self.couple)) if given is None else given

    def _bank(self):
        # The play modes' questions only: never the Daily Question's set.
        bank = Question.objects.filter(level__in=allowed(self.level)).exclude(mode=DAILY)
        if not self.explicit:
            bank = bank.exclude(category=EXPLICIT)
        if self.without:
            bank = bank.exclude(category__in=[c for c in self.without if not c.startswith(STAGE)])
            bank = bank.exclude(stage__in=[c.removeprefix(STAGE) for c in self.without if c.startswith(STAGE)])
        # A friends space: never anything for couples only; a couple space:
        # never anything for friends only.
        return bank.filter(audience__in=for_space(_is_friends(self.couple)))

    def _custom(self):
        levels = Q(level__in=allowed(self.level))
        if SPICY in allowed(self.level):  # Not reviewed yet: counts as Spicy.
            levels |= Q(level__isnull=True)
        return CustomQuestion.objects.filter(levels, space=self.couple)

    def all(self):
        bank = self._bank()
        custom = self._custom()
        if self.mode != "mixed":
            bank, custom = bank.filter(mode=self.mode), custom.filter(mode=self.mode)
        cards, seen = [], set()
        for question in [*bank.order_by("pk"), *custom.order_by("created_at")]:
            text = card_for_question(question)["text"].strip().casefold()
            if text not in seen:  # The same text only once.
                seen.add(text)
                cards.append(card_for_question(question))
        return cards

    def at_depth(self, depth):
        """The keys of the cards at one depth (play.taste.DEPTHS); the space's
        own questions count at every depth."""
        _, categories = DEPTHS[depth]
        bank = set(self._bank().filter(mode=self.mode, category__in=categories).values_list("pk", flat=True))
        return {card["key"] for card in self.all() if card["custom"] or int(card["key"][2:]) in bank}

    def get(self, key):
        kind, _, pk = (key or "").partition(":")
        if not pk.isdigit():
            return None
        if kind == "q":
            question = self._bank().filter(pk=pk).first()
        elif kind == "c":
            question = self._custom().filter(pk=pk).first()
        else:
            return None
        return card_for_question(question) if question else None


class EmojiCards:
    """Emoji Decoder's puzzles for one space (game.models.EmojiPuzzle), at or
    below its comfort level; a friends space gets only those for friends.
    A card carries the answer and the hint: it stays on the server
    (play.games.guess_together decides what a player may see)."""

    def __init__(self, couple, mode=None, level=None, explicit=None, without=None):
        self.couple = couple
        self.level = level or couple_level(couple.pk)

    def _puzzles(self):
        from game.models import EmojiPuzzle

        puzzles = EmojiPuzzle.objects.filter(level__in=allowed(self.level))
        return puzzles.filter(audience__in=for_space(_is_friends(self.couple)))

    @staticmethod
    def _card(puzzle):
        return {"key": f"e:{puzzle.pk}", "emoji": puzzle.emoji, "answer": puzzle.answer,
                "alternatives": puzzle.alternatives, "hint": puzzle.hint, "difficulty": puzzle.difficulty,
                "category": puzzle.category}

    def all(self):
        return [self._card(puzzle) for puzzle in self._puzzles().order_by("pk")]

    def get(self, key):
        kind, _, pk = (key or "").partition(":")
        if kind != "e" or not pk.isdigit():
            return None
        puzzle = self._puzzles().filter(pk=pk).first()
        return self._card(puzzle) if puzzle else None


class WhoKnowsCards:
    """Who Knows Who Best's questions for one space (game.models.WhoKnowsQuestion):
    active ones, at or below its comfort level (the bank is Sweet only), for
    its kind of space: a friends space never gets couple_only ones. Plus
    the saved Daily answers that may be questions about their authors
    (play.who_knows_daily), checked again each time."""

    def __init__(self, couple, mode=None, level=None, explicit=None, without=None):
        self.couple = couple
        self.level = level or couple_level(couple.pk)

    def _questions(self):
        from game.models import WhoKnowsQuestion

        questions = WhoKnowsQuestion.objects.filter(active=True, level__in=allowed(self.level))
        return questions.filter(audience__in=for_space(_is_friends(self.couple)))

    @staticmethod
    def _card(question):
        return {"key": f"w:{question.pk}", "round": question.round, "difficulty": question.difficulty,
                "category": question.category, "text": question.text, "options": question.options}

    def all(self):
        from . import who_knows_daily

        return [*(self._card(question) for question in self._questions().order_by("pk")),
                *who_knows_daily.cards(self.couple)]

    def get(self, key):
        from . import who_knows_daily

        kind, _, pk = (key or "").partition(":")
        if kind == who_knows_daily.KEY:
            return who_knows_daily.card(self.couple, key)
        if kind != "w" or not pk.isdigit():
            return None
        question = self._questions().filter(pk=pk).first()
        return self._card(question) if question else None


class WavelengthCards:
    """Same Wavelength's prompts for one space's kind (game.wavelength)."""

    def __init__(self, couple, mode=None, level=None, explicit=None, without=None):
        self.couple = couple

    def all(self):
        from game import wavelength

        return wavelength.for_couple(_is_friends(self.couple))

    def get(self, key):
        return next((card for card in self.all() if card["key"] == key), None)


class DrawingCards:
    """Draw & Guess's words for one space's kind (game.drawing)."""

    def __init__(self, couple, mode=None, level=None, explicit=None, without=None):
        self.couple = couple

    def all(self):
        from game import drawing

        return drawing.for_couple(_is_friends(self.couple))

    def get(self, key):
        return next((card for card in self.all() if card["key"] == key), None)


class NoCards:
    """Two Truths and a Lie, where the players write everything, and Ayo."""

    def __init__(self, couple, mode=None, level=None, explicit=None, without=None):
        pass

    def all(self):
        return []

    def get(self, key):
        return None


def cards_for(couple, mode, level=None, explicit=None, without=None):
    """The card source of a room of this mode."""
    from game.drawing import MODE as DRAW
    from game.emoji import MODE as EMOJI
    from game.wavelength import MODE as WAVE
    from game.who_knows import MODE as WHO_KNOWS

    source = {EMOJI: EmojiCards, WHO_KNOWS: WhoKnowsCards, WAVE: WavelengthCards,
              DRAW: DrawingCards, "truths": NoCards, "ayo": NoCards}.get(mode, DatabaseCards)
    return source(couple, mode, level=level, explicit=explicit, without=without)
