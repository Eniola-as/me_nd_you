"""Draw & Guess's words (owner, 2026-12-24), from data/drawing_words.tsv:
the word, how hard it is to draw, who it's for, and other answers that count
("okada; motorcycle; bike"). A file rather than a table, like
game.wavelength's. Every word suits every level."""

import csv
from functools import lru_cache
from pathlib import Path

from .audience import AUDIENCES, for_space

MODE, LABEL = "draw", "Draw & Guess"
FILE = Path(__file__).resolve().parent / "data" / "drawing_words.tsv"
DIFFICULTIES = ("easy", "medium", "hard")
MAX_WORD = 32


@lru_cache(maxsize=1)
def words():
    with open(FILE, encoding="utf-8", newline="") as source:
        rows = [{key: (value or "").strip() for key, value in row.items()} for row in csv.DictReader(source, delimiter="\t")]
    for row in rows:
        row["also"] = [form.strip() for form in row["alternatives"].split(";") if form.strip()]
    return rows


def for_couple(friends):
    return [{"key": f"d:{row['ref']}", "text": row["word"], "also": row["also"], "difficulty": row["difficulty"]}
            for row in words() if row["audience"] in for_space(friends)]


def problems():
    """Every mistake in the file (tests)."""
    from .emoji import normalise

    found, seen = [], set()
    for row in words():
        for value in (row["ref"], normalise(row["word"])):
            if value in seen:
                found.append(f"{row['ref']}: repeated")
            seen.add(value)
        if row["difficulty"] not in DIFFICULTIES or row["audience"] not in dict(AUDIENCES):
            found.append(f"{row['ref']}: difficulty or audience")
        if not 2 <= len(row["word"]) <= MAX_WORD or not all(normalise(form) for form in row["also"]):
            found.append(f"{row['ref']}: word")
    return found
