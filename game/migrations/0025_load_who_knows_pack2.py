"""Load Who Knows Who Best's second set of questions: data/who_knows_pack2.tsv
(140: about 50, predict 47, rank 43; all Sweet, many of them Nigerian).

Adds rows only. The file is checked first (game.who_knows.check) and refused
as a whole if any line is wrong; a question already there is left as it is.
Reversing removes exactly these questions."""

from pathlib import Path

from django.db import migrations

from game import who_knows as wk

DATA = Path(__file__).resolve().parent.parent / "data" / "who_knows_pack2.tsv"
EXPECTED = 140


def rows():
    return wk.read(DATA.read_text(encoding="utf-8"))


def load(apps, schema_editor):
    # On top of the first set, so the per-game minimums are already met.
    wk.load(apps.get_model("game", "WhoKnowsQuestion"), rows(), minimums={})


def remove(apps, schema_editor):
    apps.get_model("game", "WhoKnowsQuestion").objects.filter(ref__in=[row["ref"] for row in rows()]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("game", "0024_load_who_knows_seed"),
    ]

    operations = [
        migrations.RunPython(load, remove),
    ]
