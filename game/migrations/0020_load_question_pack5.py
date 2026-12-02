"""Load the owner's question pack 5 (owner, 2026-12-02):
data/questions_pack5_intimacy.tsv, 192 couple-only intimacy questions and
dares, as written (real quotation marks kept as text).

- Left out: #124 (a dare the bank already has twice) and #53 (asks the
  same as a pack 2 question), the owner's review of
  data/question_packs_duplicates_pack5.tsv; and, for now, every row with
  category "explicit" (60): they load only once the both-partner opt-in
  for explicit questions exists.
- Modes: "questions" -> Questions; "spicy" -> Spicy Only; "truth" -> Truth
  or Dare as a truth; "dare" -> Truth or Dare as a dare. A spicy dare
  ("spicy|dare") is also a plain card in Spicy Only (only Truth or Dare
  and Mixed cards have a kind).
- Every row must be couple-only and is never in the Daily Question. The
  same guards as packs 2-4: a row is refused, stopping the load, for empty
  text, leftover quote escaping, an unknown value or mode, anything not
  couple-only, or anything meant for the Daily Question.

No existing question is edited. Running it again adds nothing; reversing
removes only these rows."""

import csv
import importlib
from collections import Counter
from pathlib import Path

from django.db import migrations

DATA = Path(__file__).resolve().parent.parent / "data" / "questions_pack5_intimacy.tsv"
PACK = "pack5"
DROPPED = {"124", "53"}
HELD_BACK = {"explicit"}  # Until the both-partner opt-in exists.
CATEGORIES = {"touch", "anticipation", "bold_desire", "explicit", "touch_dare", "spicy_dare"}
# suggested mode -> (Question.mode, kind)
MODES = {"questions": ("questions", ""), "spicy": ("spicy", ""), "truth": ("truth", "truth"),
         "dare": ("truth", "dare")}
EXPECTED = Counter({("questions", ""): 40, ("spicy", ""): 81, ("truth", "truth"): 113, ("truth", "dare"): 17})

_packs = importlib.import_module("game.migrations.0018_load_question_packs")


def read():
    with DATA.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))


def _check(row):
    def refuse(why):
        raise ValueError(f"{PACK} #{row.get('id')}: {why}")

    text = row.get("text") or ""
    if not text.strip():
        refuse("empty text")
    problem = _packs.quote_problem(text)
    if problem:
        refuse(f"the text {problem}: {text!r}")
    if row["category"] not in CATEGORIES:
        refuse(f"unexpected category {row['category']!r}")
    if row["audience"] != "couple_only":
        refuse("every pack 5 question is for couples only")
    if row["level"] not in ("sweet", "spicy"):
        refuse(f"unknown level {row['level']!r}")
    if row["depth"] not in ("1", "2", "3") or row["stage"] not in ("any", "talking", "together"):
        refuse("unknown depth or stage")
    modes = row["suggested_modes"].split("|")
    if "daily" in modes:
        refuse("pack 5 never goes to the Daily Question")
    unknown = [m for m in modes if m not in MODES]
    if unknown:
        refuse(f"unknown mode {unknown[0]!r}")
    if row.get("refreshable", "no") not in ("yes", "no"):
        refuse("refreshable must be yes or no")
    return modes


def planned():
    out = []
    for row in read():
        modes = _check(row)
        if row["id"] in DROPPED or row["category"] in HELD_BACK:
            continue
        for suggested in modes:
            mode, kind = MODES[suggested]
            out.append({"text": row["text"], "mode": mode, "kind": kind, "level": row["level"],
                        "audience": row["audience"], "depth": None, "category": row["category"],
                        "stage": row["stage"], "refreshable": row.get("refreshable") == "yes"})
    return out


def load_pack(apps, schema_editor):
    Question = apps.get_model("game", "Question")
    rows = planned()
    have = set(Question.objects.filter(mode__in={m for m, _ in MODES.values()})
               .values_list("mode", "kind", "text"))
    Question.objects.bulk_create(
        [Question(**row) for row in rows if (row["mode"], row["kind"], row["text"]) not in have], batch_size=500)
    counts = Counter(Question.objects.filter(category__in=CATEGORIES).values_list("mode", "kind"))
    print(f"\n  Question pack 5: {sum(counts.values())} loaded (questions {counts[('questions', '')]}, spicy "
          f"{counts[('spicy', '')]}, truths {counts[('truth', 'truth')]}, dares {counts[('truth', 'dare')]}); "
          f"expected {sum(EXPECTED.values())} (questions 40, spicy 81, truths 113, dares 17). Explicit rows "
          f"held back until the opt-in exists.")


def remove_pack(apps, schema_editor):
    Question = apps.get_model("game", "Question")
    for row in planned():
        Question.objects.filter(text=row["text"], mode=row["mode"], kind=row["kind"],
                                category=row["category"]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("game", "0019_load_question_pack4"),
    ]

    operations = [
        migrations.RunPython(load_pack, remove_pack),
    ]
