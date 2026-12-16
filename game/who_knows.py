"""Who Knows Who Best's question bank (docs/WHO_KNOWS_PLAN.md §5). The
reviewer writes it as a TSV in the format of
me_nd_you_review/WHO_KNOWS_TSV_FORMAT.md; `read` reads it, `check` lists
every problem with its line number, and `load` adds it to the bank only
when nothing is wrong. Pure functions, apart from `load`."""

import re
import unicodedata
from collections import Counter

from .audience import COUPLE_ONLY, FRIENDS_OK, FRIENDS_ONLY
from .emoji import EASY, HARD, MEDIUM, normalise

MODE = "who_knows"  # A play mode of its own: no custom prompts.
LABEL = "Who Knows Who Best"

ABOUT, PREDICT, RANK = "about", "predict", "rank"
# Played in this order. Round 3 is the bet round (play.games.bet), which
# needs a clear right or wrong, so Rank It comes second (owner, 2026-12-13).
ROUNDS = [(ABOUT, "About me"), (RANK, "Rank It"), (PREDICT, "Predict My Answer")]
ROUND_KEYS = [key for key, _ in ROUNDS]
BANK_ROUNDS = [ABOUT, PREDICT, RANK]  # The reviewer's file's order, for the loader's messages and counts.
# The question model's choices keep the order its migration was made with, so the swap needs no migration.
BANK_CHOICES = [(key, dict(ROUNDS)[key]) for key in BANK_ROUNDS]
REF_LETTER = {ABOUT: "A", PREDICT: "P", RANK: "R"}
DIFFICULTY_KEYS = [EASY, MEDIUM, HARD]
POINTS = {EASY: 1, MEDIUM: 2, HARD: 3}
AUDIENCE_KEYS = [COUPLE_ONLY, FRIENDS_OK, FRIENDS_ONLY]
SPACES = [("couples", (COUPLE_ONLY, FRIENDS_OK)), ("friends", (FRIENDS_ONLY, FRIENDS_OK))]
CATEGORIES = ["Food", "Money", "Weekends", "Habits", "Travel", "Entertainment", "Home", "Work and study",
              "Growing up", "Friendship", "Us", "What if"]

# A round's questions by difficulty: 10 questions, 20 points. About me is
# split between its two subjects (1 easy, 3 medium, 1 hard each), which
# the usual 3:4:3 can't be (owner, 2026-12-11).
ROUND_MIX = {
    ABOUT: {EASY: 2, MEDIUM: 6, HARD: 2},
    PREDICT: {EASY: 3, MEDIUM: 4, HARD: 3},
    RANK: {EASY: 3, MEDIUM: 4, HARD: 3},
}
GAMES_BEFORE_REPEATS = 4
# What each kind of space needs at least (owner, 2026-12-11: 4 games).
MINIMUMS = {round_: {d: n * GAMES_BEFORE_REPEATS for d, n in mix.items()} for round_, mix in ROUND_MIX.items()}

COLUMNS = ["ref", "round", "audience", "difficulty", "category", "text", "options", "note"]
MAX_TEXT, MAX_OPTION = 120, 40
OPTIONS_ALLOWED = {ABOUT: (2, 4), PREDICT: (2, 4), RANK: (4, 4)}
OPTION_SEPARATOR = "|"
# The same text is shown to both players in About me (owner, 2026-12-11).
_YOU = re.compile(r"\byou(?:r|rs|rself|rselves)?\b", re.IGNORECASE)
_REF = re.compile(r"^WK-([A-Z])-(\d{3})$")


class Rows(list):
    """The file's rows, each a dict with its line number; `header` is line 1."""

    header = None


def read(text):
    rows = Rows()
    lines = text.splitlines()
    rows.header = lines[0].split("\t") if lines else []
    for number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        cells = line.split("\t")
        row = {"line": number, "columns": len(cells)}
        if len(cells) == len(COLUMNS):
            row.update({name: cell.strip() for name, cell in zip(COLUMNS, cells)})
            row["options"] = [option.strip() for option in cells[COLUMNS.index("options")].split(OPTION_SEPARATOR)]
        rows.append(row)
    return rows


def _one_of(name, value, allowed):
    return None if value in allowed else f"{name} '{value}' isn't one of {', '.join(allowed)}"


def _row_problems(row, first_line_of_ref):
    if row["columns"] != len(COLUMNS):
        return [f"{row['columns']} columns, {len(COLUMNS)} expected"]
    problems = [problem for problem in (
        _one_of("round", row["round"], BANK_ROUNDS),
        _one_of("audience", row["audience"], AUDIENCE_KEYS),
        _one_of("difficulty", row["difficulty"], DIFFICULTY_KEYS),
    ) if problem]
    if row["category"] not in CATEGORIES:
        problems.append(f"category '{row['category']}' isn't in the list (spelled exactly)")
    ref, round_ = row["ref"], row["round"]
    match = _REF.match(ref)
    if not match:
        problems.append(f"ref {ref} isn't like WK-A-001")
    elif round_ in REF_LETTER and match.group(1) != REF_LETTER[round_]:
        problems.append(f"ref {ref} doesn't match round {round_} (WK-{REF_LETTER[round_]}-…)")
    if ref in first_line_of_ref:
        problems.append(f"ref {ref} is already used on line {first_line_of_ref[ref]}")
    text = row["text"]
    if not text:
        problems.append("the text is empty")
    elif len(text) > MAX_TEXT:
        problems.append(f"the text is {len(text)} characters, at most {MAX_TEXT}")
    if round_ == ABOUT and _YOU.search(text):
        problems.append("About me questions can't say \"you\" or \"your\"")
    problems += _option_problems(round_, row["options"])
    return problems


def _visible(text):
    """The text without spaces or invisible characters (zero-width ones)."""
    return "".join(c for c in text if not c.isspace() and unicodedata.category(c) != "Cf")


def _option_problems(round_, options):
    if round_ not in OPTIONS_ALLOWED:
        return []
    low, high = OPTIONS_ALLOWED[round_]
    if not low <= len(options) <= high:
        wanted = f"exactly {low}" if low == high else f"{low} to {high}"
        return [f"{round_} needs {wanted} options, not {len(options)}"]
    problems, seen = [], {}
    for number, option in enumerate(options, start=1):
        if not _visible(option):
            problems.append(f"option {number} is empty")
        elif len(option) > MAX_OPTION:
            problems.append(f"option {number} is {len(option)} characters, at most {MAX_OPTION}")
        else:
            # Emoji-only options (WK-A-080) have no letters or numbers to
            # compare, so they're compared as written (owner, 2026-12-12).
            key = normalise(option) or ("as written", _visible(option))
            if key in seen:
                problems.append(f"options {seen[key]} and {number} are the same")
            else:
                seen[key] = number
    return problems


def _shortfalls(rows, minimums):
    problems = []
    for space, audiences in SPACES:
        counts = Counter((row["round"], row["difficulty"]) for row in rows if row["audience"] in audiences)
        for round_ in BANK_ROUNDS:
            for difficulty in DIFFICULTY_KEYS:
                wanted = minimums.get(round_, {}).get(difficulty, 0)
                if counts[round_, difficulty] < wanted:
                    problems.append(f"{space} spaces: {round_} {difficulty} has {counts[round_, difficulty]}, "
                                    f"at least {wanted} needed")
    return problems


def check(rows, minimums=MINIMUMS):
    """Every problem in the file, as "line N: reason"; [] when it may load.
    A question that repeats another (compared without case, accents,
    punctuation, spaces or a leading a/an/the) is refused in any round."""
    if rows.header != COLUMNS:
        return ["line 1: the header must be exactly: " + " ⇥ ".join(COLUMNS)]
    problems, good, first_line_of_ref, first_line_of_text = [], [], {}, {}
    for row in rows:
        found = _row_problems(row, first_line_of_ref)
        if row["columns"] == len(COLUMNS):
            first_line_of_ref.setdefault(row["ref"], row["line"])
        if found:
            problems += [f"line {row['line']}: {problem}" for problem in found]
            continue
        key = normalise(row["text"])
        if key in first_line_of_text:
            line, ref = first_line_of_text[key]
            problems.append(f"line {row['line']}: repeats line {line} ({ref})")
            continue
        first_line_of_text[key] = (row["line"], row["ref"])
        good.append(row)
    return problems + _shortfalls(good, minimums)


def load(model, rows, minimums=MINIMUMS):
    """Adds the file's new questions to the bank (`model`: WhoKnowsQuestion,
    or its historical model in a migration), or refuses the whole file. A
    ref already in the bank is left as it is, but can't change round. The
    counts always go to the build log."""
    problems = check(rows, minimums=minimums)
    shipped = dict(model.objects.values_list("ref", "round"))
    problems += [f"line {row['line']}: ref {row['ref']} already shipped as a {shipped[row['ref']]} question"
                 for row in rows if row.get("ref") in shipped and shipped[row["ref"]] != row.get("round")]
    if problems:
        raise ValueError("Who Knows Who Best: the file was refused: " + "; ".join(problems))
    new = [model(ref=row["ref"], round=row["round"], audience=row["audience"], difficulty=row["difficulty"],
                 category=row["category"], text=row["text"], options=row["options"])
           for row in rows if row["ref"] not in shipped]
    model.objects.bulk_create(new)
    counts = Counter(model.objects.values_list("round", flat=True))
    summary = ", ".join(f"{round_} {counts[round_]}" for round_ in BANK_ROUNDS)
    print(f"\n  Who Knows Who Best: {sum(counts.values())} questions ({summary}); {len(new)} added.")
