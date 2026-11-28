"""Who each bank question is for (owner, 2026-11-27).

Every bank question gets an audience, couples only by default. The 1,404
rows of data/friends_audience.tsv marked friends_ok are marked for friends
too, matched by mode, kind and text like 0012 (ids can differ between
databases; the dares are written as mode "truth (dare)"), and only among
Sweet questions: a Spicy question is couples only by rule. A question that
isn't found (say, edited in the admin) stays couples only, never the other
way round. The build log shows the count (1,404 expected). No text
changes; reversing removes the field.
"""

import csv
from pathlib import Path

from django.db import migrations, models

DATA = Path(__file__).resolve().parent.parent / "data"
AUDIENCE = DATA / "friends_audience.tsv"
AUDIENCES = [("couple_only", "Couples only"), ("friends_ok", "Friends too")]


def friends_questions():
    """(mode, kind or None, text) for every question friends may get."""
    with AUDIENCE.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file, delimiter="\t"):
            if row["audience"] != "friends_ok":
                continue
            if row["mode"] == "truth (dare)":
                yield ("truth", "dare", row["text"])
            else:
                yield (row["mode"], row["kind"] or None, row["text"])


def mark_friends_ok(apps, schema_editor):
    Question = apps.get_model("game", "Question")
    wanted = list(friends_questions())
    pks = set()
    for mode, kind, text in wanted:
        found = Question.objects.filter(mode=mode, text=text, level="sweet")
        if kind is not None:
            found = found.filter(kind=kind)
        pks.update(found.values_list("pk", flat=True))
    pks = sorted(pks)
    for start in range(0, len(pks), 500):
        Question.objects.filter(pk__in=pks[start:start + 500]).update(audience="friends_ok")
    # Always in the build log, so the deploy can be checked.
    note = "" if len(pks) == len(wanted) else "; any not found stay couples only"
    print(f"\n  Audience: {len(pks)} questions marked for friends too, {len(wanted)} expected{note}.")


class Migration(migrations.Migration):

    dependencies = [
        ("game", "0013_mixed_card_types"),
    ]

    operations = [
        migrations.AddField(
            model_name="question",
            name="audience",
            field=models.CharField(choices=AUDIENCES, db_default="couple_only", default="couple_only", max_length=12),
        ),
        # Reversing drops the field, so there is nothing to undo here.
        migrations.RunPython(mark_friends_ok, migrations.RunPython.noop),
    ]
