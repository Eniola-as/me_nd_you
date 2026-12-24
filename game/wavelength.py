"""Same Wavelength's prompts (docs/EXPANSION_PLAN.md §5.2), from
data/wavelength.tsv: the prompt, who it's for, and the accepted ways of
saying one thing ("bus=danfo=yellow bus; rain=rainfall"). A file rather than
a table: they are short, public and change only with the code."""

import csv
from functools import lru_cache
from pathlib import Path

from .audience import AUDIENCES, for_space

MODE, LABEL = "wave", "Same Wavelength"
FILE = Path(__file__).resolve().parent / "data" / "wavelength.tsv"


@lru_cache(maxsize=1)
def prompts():
    with open(FILE, encoding="utf-8", newline="") as source:
        rows = [{key: (value or "").strip() for key, value in row.items()} for row in csv.DictReader(source, delimiter="\t")]
    for row in rows:
        row["groups"] = [[form.strip() for form in group.split("=")] for group in row["alternatives"].split(";") if group.strip()]
    return rows


def for_couple(friends):
    return [{"key": f"p:{row['ref']}", "text": row["prompt"], "groups": row["groups"]}
            for row in prompts() if row["audience"] in for_space(friends)]


def problems():
    """Every mistake in the file (tests)."""
    from .emoji import normalise

    found, refs, texts = [], set(), set()
    for row in prompts():
        text = normalise(row["prompt"])
        if row["ref"] in refs or text in texts:
            found.append(f"{row['ref']}: repeated")
        refs.add(row["ref"])
        texts.add(text)
        if row["audience"] not in dict(AUDIENCES):
            found.append(f"{row['ref']}: audience {row['audience']}")
        if not 5 <= len(row["prompt"]) <= 80:
            found.append(f"{row['ref']}: length")
        if any(len(group) < 2 or not all(normalise(form) for form in group) for group in row["groups"]):
            found.append(f"{row['ref']}: alternatives")
    return found
