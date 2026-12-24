"""Load Who Knows Who Best's first questions: the reviewer's file
data/who_knows_seed.tsv (240: about 84, predict 78, rank 78; all Sweet).

Adds rows to the table from game 0023 and changes nothing else. The file
is checked first (game.who_knows.check) and refused as a whole if any line
is wrong; a question already there is left as it is. Reversing removes
exactly these questions."""

from pathlib import Path

from django.db import migrations

from game import who_knows as wk

DATA = Path(__file__).resolve().parent.parent / "data" / "who_knows_seed.tsv"
EXPECTED = 240


def rows():
    return wk.read(DATA.read_text(encoding="utf-8"))


def load(apps, schema_editor):
    wk.load(apps.get_model("game", "WhoKnowsQuestion"), rows())
    print(f"  Who Knows Who Best: expected {EXPECTED} (about 84, predict 78, rank 78).")


def remove(apps, schema_editor):
    apps.get_model("game", "WhoKnowsQuestion").objects.filter(ref__in=[row["ref"] for row in rows()]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("game", "0023_who_knows_question"),
    ]

    operations = [
        migrations.RunPython(load, remove),
    ]
