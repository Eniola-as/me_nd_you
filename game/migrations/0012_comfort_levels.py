"""Comfort levels for the question bank (owner, 2026-10-28).

Every bank question gets a level, Spicy by default. Two owner-approved lists
are marked Sweet, matched by mode, kind and text (ids can differ between
databases):
- the 700 Sweet rows of data/sweet_spicy_classification.tsv, which covers the
  2,067 original questions and dares (the dares written as mode
  "truth (dare)");
- the 1,038 questions imported in 0011, all Sweet.
The level belongs to the text, so every exact match is marked. A question
that isn't found (say, edited in the admin) simply stays Spicy, never the
other way round. The build log shows the count (1,738 expected).
Custom questions get an empty level: the couple reviews them, and
they count as Spicy until then. No text changes; reversing removes only the
two fields.
"""

import csv
from pathlib import Path

from django.db import migrations, models

DATA = Path(__file__).resolve().parent.parent / "data"
CLASSIFICATION = DATA / "sweet_spicy_classification.tsv"
IMPORTED = DATA / "me_and_you_new_questions.tsv"
IMPORT_DROPPED = {"397", "398"}  # Left out by 0011.
LEVELS = [("sweet", "Sweet"), ("spicy", "Spicy")]


def _read(path):
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t"))


def sweet_questions():
    """(mode, kind or None, text) for every question to mark Sweet."""
    for row in _read(CLASSIFICATION):
        if row["level"] == "Sweet":
            if row["mode"] == "truth (dare)":
                yield ("truth", "dare", row["text"])
            else:
                yield (row["mode"], None, row["text"])
    for row in _read(IMPORTED):
        if row["number"] not in IMPORT_DROPPED:
            yield (row["mode"], row["kind"], row["text"])


def mark_sweet(apps, schema_editor):
    Question = apps.get_model("game", "Question")
    wanted = list(sweet_questions())
    pks = set()
    for mode, kind, text in wanted:
        found = Question.objects.filter(mode=mode, text=text)
        if kind is not None:
            found = found.filter(kind=kind)
        pks.update(found.values_list("pk", flat=True))
    pks = sorted(pks)
    for start in range(0, len(pks), 500):
        Question.objects.filter(pk__in=pks[start:start + 500]).update(level="sweet")
    # Always in the build log, so the deploy can be checked.
    note = "" if len(pks) == len(wanted) else "; any not found stay Spicy"
    print(f"\n  Comfort levels: {len(pks)} questions marked Sweet, {len(wanted)} expected{note}.")


class Migration(migrations.Migration):

    dependencies = [
        ("game", "0011_new_questions"),
    ]

    operations = [
        migrations.AddField(
            model_name="question",
            name="level",
            field=models.CharField(choices=LEVELS, db_default="spicy", default="spicy", max_length=10),
        ),
        # Reversing drops the field, so there is nothing to undo here.
        migrations.RunPython(mark_sweet, migrations.RunPython.noop),
        migrations.AddField(
            model_name="customquestion",
            name="level",
            field=models.CharField(blank=True, choices=LEVELS, default=None, max_length=10, null=True),
        ),
    ]
