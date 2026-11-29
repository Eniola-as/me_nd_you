"""Emoji Decoder (owner, 2026-11-28): both players decode the same emoji
puzzle, in Race or Team up (play.games.play_style).

The puzzles are the owner's file, data/emoji_puzzles.tsv (game migration
0015). This module holds what both the puzzles and the game need: the
mode, the difficulties, the points, the timers, the tries and how a guess
is compared."""

import re
import unicodedata

MODE = "emoji"  # A play mode of its own: no questions, no custom prompts.
LABEL = "Emoji Decoder"

EASY, MEDIUM, HARD = "easy", "medium", "hard"
DIFFICULTIES = [(EASY, "Easy"), (MEDIUM, "Medium"), (HARD, "Hard")]  # Easiest first.
POINTS = {EASY: 2, MEDIUM: 3, HARD: 4}

SECONDS = {EASY: 45, MEDIUM: 60, HARD: 75}  # The server keeps the time (owner, 2026-11-28).
RACE_TRIES = 3  # Each.
TEAM_TRIES = 5  # Between them.

PER_ROUND = 10
# Round 1, then every later round: how many of each difficulty, and what a
# hint costs.
FIRST_ROUND = {EASY: 5, MEDIUM: 4, HARD: 1}
LATER_ROUNDS = {MEDIUM: 5, HARD: 5}
HINT_COST = {1: 1}  # Round 1; every later round costs LATER_HINT_COST.
LATER_HINT_COST = 2


def round_plan(number):
    """{difficulty: how many} for this round (1 is the first)."""
    return FIRST_ROUND if number == 1 else LATER_ROUNDS


def hint_cost(number):
    return HINT_COST.get(number, LATER_HINT_COST)


def words(answer):
    """How many words the answer has, shown from the start ("2 words")."""
    return len((answer or "").split())


ARTICLES = {"a", "an", "the"}
_DROPPED = re.compile(r"['’‘`.]")  # Gone without a trace: "don't" is "dont".


def _words(text):
    """Lowercase words without accents or punctuation; "&" reads as "and"."""
    text = unicodedata.normalize("NFKD", (text or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = _DROPPED.sub("", text.replace("&", " and "))
    return re.sub(r"[\W_]+", " ", text).split()


def normalise(text):
    """A guess or an answer as compared (owner, 2026-11-28): no case,
    accents, punctuation or spaces at all, "&" as "and", and no leading
    "a", "an" or "the" (unless that is all there is). "aso ebi", "aso-ebi"
    and "Asoebi" are the same."""
    words = _words(text)
    if len(words) > 1 and words[0] in ARTICLES:
        words = words[1:]
    return "".join(words)


def accepted(answer, alternatives):
    """The normalised forms a correct guess may take."""
    return sorted({form for form in (normalise(answer), *(normalise(a) for a in alternatives)) if form})


_TONES_AND_VARIATIONS = re.compile("[\U0001F3FB-\U0001F3FF︎️]")


def emoji_key(text):
    """A puzzle's emoji, compared without skin tones or variation marks: two
    puzzles may not share one (owner, 2026-11-28)."""
    return _TONES_AND_VARIATIONS.sub("", text or "")


_REGIONAL = range(0x1F1E6, 0x1F200)  # Two of these make a flag.
_SKIN_TONES = range(0x1F3FB, 0x1F400)
_VARIATION, _KEYCAP, _JOINER = 0xFE0F, 0x20E3, 0x200D
_KEYCAP_BASES = set(map(ord, "0123456789#*"))
# The older emoji below U+1F000; everything else there ("½", "·", "–") is text.
_OLD_EMOJI = range(0x2194, 0x2C00)
_OLD_EMOJI_SINGLES = {0xA9, 0xAE, 0x203C, 0x2049, 0x2122, 0x2139, 0x3030, 0x303D, 0x3297, 0x3299}
NOTO_RELEASE = "https://raw.githubusercontent.com/googlefonts/noto-emoji/v2.051"


def _starts_emoji(points, i):
    point = points[i]
    if point in _KEYCAP_BASES:
        rest = points[i + 1:i + 3]
        return rest[:1] == [_KEYCAP] or rest == [_VARIATION, _KEYCAP]
    return (point >= 0x1F000 and point not in _SKIN_TONES) or point in _OLD_EMOJI or point in _OLD_EMOJI_SINGLES


def image_keys(text):
    """The image names for a puzzle's emoji (owner, 2026-11-29: drawn with
    Noto): one per emoji, its code points in hex joined by "-", variation
    marks dropped. Flags, skin tones, keycaps and joined emoji stay whole;
    words, numbers and signs like "½" are text and get none.
    static/js/emoji-images.js names them the same way."""
    points = [ord(char) for char in text or ""]
    keys, i = [], 0
    while i < len(points):
        if not _starts_emoji(points, i):
            i += 1
            continue
        emoji = [points[i]]
        i += 1
        if emoji[0] in _REGIONAL and i < len(points) and points[i] in _REGIONAL:
            emoji.append(points[i])
            i += 1
        while i < len(points):
            if points[i] in (_VARIATION, _KEYCAP) or points[i] in _SKIN_TONES:
                emoji.append(points[i])
                i += 1
            elif points[i] == _JOINER and i + 1 < len(points):
                emoji += points[i:i + 2]
                i += 2
            else:
                break
        keys.append("-".join(f"{point:x}" for point in emoji if point != _VARIATION))
    return keys


def noto_url(key):
    """Where Noto's release keeps one image (fetch_emoji_images)."""
    points = [int(part, 16) for part in key.split("-")]
    name = "emoji_u" + "_".join(f"{point:04x}" for point in points) + ".svg"
    if all(point in _REGIONAL for point in points):
        return f"{NOTO_RELEASE}/third_party/region-flags/waved-svg/{name}"
    return f"{NOTO_RELEASE}/svg/{name}"


def hint_leaks(answer, alternatives, hint):
    """The answer and alternatives found inside the hint, ignoring case,
    accents, punctuation and spaces. A puzzle must have none."""
    squashed = "".join(_words(hint))
    return [form for form in (answer, *alternatives) if normalise(form) and normalise(form) in squashed]
