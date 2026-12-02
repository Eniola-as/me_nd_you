"""Load the owner's question packs (owner, 2026-12-02):
data/questions_pack2.tsv (974 rows) and data/questions_pack3_research.tsv
(270 rows), as written, with no quote escaping.

- Each row goes into its suggested modes among Questions, the Daily
  Question and Spicy Only. Truth or Dare is left for later (a smaller,
  bolder set).
- The 64 rows of data/question_packs_dropped.tsv are left out: the owner's
  approved duplicate review.
- category, stage and refreshable are stored; depth only on Daily rows.
- Pack 2 #481 is couple-only; pack 3's friendship rows are for friends
  spaces only.
- A row is refused, stopping the load, if its text is empty, starts or ends
  with a quote character or holds doubled quotes (""), or if a Spicy row is
  for friends or meant for the Daily Question. The database refuses those
  last two as well (game 0017).

No existing question is edited. Running it again adds nothing; reversing
removes only these rows."""

import csv
from collections import Counter
from pathlib import Path

from django.db import migrations

DATA = Path(__file__).resolve().parent.parent / "data"
FILES = [("pack2", "questions_pack2.tsv"), ("pack3", "questions_pack3_research.tsv")]
DROPPED = DATA / "question_packs_dropped.tsv"
LOADED_MODES = ("questions", "daily", "spicy")  # Not "truth" yet (owner, 2026-12-02).
KNOWN_MODES = {"questions", "daily", "spicy", "truth"}
AUDIENCE_CHANGES = {("pack2", "481"): "couple_only"}  # "What do you think love should feel like?"
FRIENDS_ONLY_CATEGORIES = {("pack3", "friendship")}
EXPECTED = {"questions": 1053, "daily": 1053, "spicy": 127}
QUOTES = "\"'“”‘’"


def _read(name):
    with (DATA / name).open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))


def read():
    """(pack, row) for every row of both files."""
    return [(pack, row) for pack, name in FILES for row in _read(name)]


def dropped():
    return {(row["pack"], row["id"]) for row in _read(DROPPED.name)}


def quote_problem(text):
    """Why this text looks like leftover CSV quoting, or None."""
    if text[:1] in QUOTES or text[-1:] in QUOTES:
        return "starts or ends with a quote character"
    if '""' in text:
        return 'holds doubled quotes ("")'
    return None


def _check(pack, row):
    def refuse(why):
        raise ValueError(f"{pack} #{row.get('id')}: {why}")

    text = row.get("text") or ""
    if not text.strip():
        refuse("empty text")
    problem = quote_problem(text)
    if problem:
        refuse(f"the text {problem}: {text!r}")
    if row["level"] not in ("sweet", "spicy"):
        refuse(f"unknown level {row['level']!r}")
    if row["audience"] not in ("couple_only", "friends_ok"):
        refuse(f"unknown audience {row['audience']!r}")
    if row["depth"] not in ("1", "2", "3"):
        refuse(f"unknown depth {row['depth']!r}")
    if row["stage"] not in ("any", "talking", "together"):
        refuse(f"unknown stage {row['stage']!r}")
    modes = row["suggested_modes"].split("|")
    if not set(modes) <= KNOWN_MODES:
        refuse(f"unknown mode in {row['suggested_modes']!r}")
    if row.get("refreshable", "no") not in ("yes", "no"):
        refuse(f"refreshable must be yes or no, not {row['refreshable']!r}")
    if row["level"] == "spicy" and row["audience"] != "couple_only":
        refuse("a Spicy question can't be for friends")
    if row["level"] == "spicy" and "daily" in modes:
        refuse("a Spicy question can't go to the Daily Question")
    return modes


def planned():
    """Every question to add: dicts of Question fields."""
    skip, out = dropped(), []
    for pack, row in read():
        modes = _check(pack, row)
        if (pack, row["id"]) in skip:
            continue
        audience = AUDIENCE_CHANGES.get((pack, row["id"]), row["audience"])
        if (pack, row["category"]) in FRIENDS_ONLY_CATEGORIES:
            audience = "friends_only"
        for mode in modes:
            if mode not in LOADED_MODES:
                continue
            out.append({"text": row["text"], "mode": mode, "level": row["level"], "audience": audience,
                        "depth": int(row["depth"]) if mode == "daily" else None, "category": row["category"],
                        "stage": row["stage"], "refreshable": row.get("refreshable") == "yes"})
    return out


def load_packs(apps, schema_editor):
    Question = apps.get_model("game", "Question")
    rows = planned()
    have = set(Question.objects.filter(mode__in=LOADED_MODES).values_list("mode", "text"))
    new = [row for row in rows if (row["mode"], row["text"]) not in have]
    Question.objects.bulk_create([Question(kind="", **row) for row in new], batch_size=500)
    counts = Counter(Question.objects.exclude(category="").values_list("mode", flat=True))
    print(f"\n  Question packs: {sum(counts.values())} loaded (questions {counts['questions']}, daily "
          f"{counts['daily']}, spicy {counts['spicy']}); expected {sum(EXPECTED.values())} (questions "
          f"{EXPECTED['questions']}, daily {EXPECTED['daily']}, spicy {EXPECTED['spicy']}).")


def remove_packs(apps, schema_editor):
    Question = apps.get_model("game", "Question")
    for row in planned():
        Question.objects.filter(text=row["text"], mode=row["mode"], category=row["category"]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("game", "0017_question_pack_fields"),
    ]

    operations = [
        migrations.RunPython(load_packs, remove_packs),
    ]
