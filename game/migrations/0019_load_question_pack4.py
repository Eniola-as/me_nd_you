"""Load the owner's question pack 4 (owner, 2026-12-02):
data/questions_pack4_hottakes.tsv, 126 opinion and debate questions about
dating, relationships and friendship in general ("How long should a
talking stage last?").

- Each row goes into Questions and the Daily Question (stage "any",
  depth 1), as the file suggests. They're friends_ok on purpose: they
  aren't romantic towards the other player, so friends can debate them
  too (categories hot_take_dating, hot_take_friendship, agree_disagree).
- Checked against the bank and packs 2-3 (2026-12-02): nothing dropped.
  Three close pairs are kept on purpose (#72 and #102; #5 with the "I
  like you" question; #63 with "you or me?").
- The same checks as packs 2-3 (game 0018), so the same guards: a row is
  refused, stopping the load, for empty text, leftover quote escaping, an
  unknown value, or a Spicy row for friends or the Daily Question.

No existing question is edited. Running it again adds nothing; reversing
removes only these rows."""

import csv
import importlib
from collections import Counter
from pathlib import Path

from django.db import migrations

DATA = Path(__file__).resolve().parent.parent / "data" / "questions_pack4_hottakes.tsv"
PACK = "pack4"
LOADED_MODES = ("questions", "daily")
EXPECTED = {"questions": 126, "daily": 126}
CATEGORIES = {"hot_take_dating", "hot_take_friendship", "agree_disagree"}

_packs = importlib.import_module("game.migrations.0018_load_question_packs")


def read():
    with DATA.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))


def planned():
    out = []
    for row in read():
        modes = _packs._check(PACK, row)
        if row["category"] not in CATEGORIES:
            raise ValueError(f"{PACK} #{row['id']}: unexpected category {row['category']!r}")
        for mode in modes:
            if mode not in LOADED_MODES:
                continue
            out.append({"text": row["text"], "mode": mode, "level": row["level"], "audience": row["audience"],
                        "depth": int(row["depth"]) if mode == "daily" else None, "category": row["category"],
                        "stage": row["stage"], "refreshable": row.get("refreshable") == "yes"})
    return out


def load_pack(apps, schema_editor):
    Question = apps.get_model("game", "Question")
    rows = planned()
    have = set(Question.objects.filter(mode__in=LOADED_MODES).values_list("mode", "text"))
    Question.objects.bulk_create([Question(kind="", **row) for row in rows if (row["mode"], row["text"]) not in have],
                                 batch_size=500)
    counts = Counter(Question.objects.filter(category__in=CATEGORIES).values_list("mode", flat=True))
    print(f"\n  Question pack 4: {sum(counts.values())} loaded (questions {counts['questions']}, daily "
          f"{counts['daily']}); expected {sum(EXPECTED.values())} (questions {EXPECTED['questions']}, daily "
          f"{EXPECTED['daily']}).")


def remove_pack(apps, schema_editor):
    Question = apps.get_model("game", "Question")
    for row in planned():
        Question.objects.filter(text=row["text"], mode=row["mode"], category=row["category"]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("game", "0018_load_question_packs"),
    ]

    operations = [
        migrations.RunPython(load_pack, remove_pack),
    ]
