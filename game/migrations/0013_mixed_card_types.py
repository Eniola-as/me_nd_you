"""Mixed card types (owner, 2026-11-26). In Mixed each card plays its own
mode's way, from stored data rather than its text (game.card_types). Cards
from other modes already say what they are; the 250 Mixed bank cards get a
kind from the owner-approved data/mixed_card_types.tsv: 93 truths, 50
dares, 21 challenges, and 86 plain questions, which keep no kind. Matched
by exact text among Mixed cards; one that isn't found (say, edited in the
admin) plays as a plain question, and the build log shows the count (164
expected). Reversing clears the Mixed kinds, then restores the old rule.
"""

import csv
from pathlib import Path

from django.db import migrations, models

DATA = Path(__file__).resolve().parent.parent / "data" / "mixed_card_types.tsv"
KINDS = {"truth", "dare", "challenge"}  # "question" keeps no kind.


def mark_kinds(apps, schema_editor):
    Question = apps.get_model("game", "Question")
    with DATA.open(encoding="utf-8", newline="") as file:
        wanted = [(row["type"], row["text"]) for row in csv.DictReader(file, delimiter="\t") if row["type"] in KINDS]
    marked = sum(Question.objects.filter(mode="mixed", text=text).update(kind=kind) for kind, text in wanted)
    # Always in the build log, so the deploy can be checked.
    note = "" if marked == len(wanted) else "; any not found play as questions"
    print(f"\n  Mixed card types: {marked} cards marked, {len(wanted)} expected{note}.")


def clear_kinds(apps, schema_editor):
    apps.get_model("game", "Question").objects.filter(mode="mixed").update(kind="")
    apps.get_model("game", "CustomQuestion").objects.filter(mode="mixed").update(kind="")


class Migration(migrations.Migration):

    dependencies = [
        ('game', '0012_comfort_levels'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='customquestion',
            name='game_customquestion_kind_matches_mode',
        ),
        migrations.RemoveConstraint(
            model_name='question',
            name='game_question_kind_matches_mode',
        ),
        migrations.AlterField(
            model_name='customquestion',
            name='kind',
            field=models.CharField(blank=True, choices=[('truth', 'Truth'), ('dare', 'Dare'), ('challenge', 'Challenge')], default='', max_length=10),
        ),
        migrations.AlterField(
            model_name='question',
            name='kind',
            field=models.CharField(blank=True, choices=[('truth', 'Truth'), ('dare', 'Dare'), ('challenge', 'Challenge')], default='', max_length=10),
        ),
        migrations.AddConstraint(
            model_name='customquestion',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('kind__in', ['truth', 'dare']), ('mode', 'truth')), models.Q(('kind__in', ['', 'truth', 'dare', 'challenge']), ('mode', 'mixed')), models.Q(models.Q(('mode__in', ['truth', 'mixed']), _negated=True), ('kind', '')), _connector='OR'), name='game_customquestion_kind_matches_mode'),
        ),
        migrations.AddConstraint(
            model_name='question',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('kind__in', ['truth', 'dare']), ('mode', 'truth')), models.Q(('kind__in', ['', 'truth', 'dare', 'challenge']), ('mode', 'mixed')), models.Q(models.Q(('mode__in', ['truth', 'mixed']), _negated=True), ('kind', '')), _connector='OR'), name='game_question_kind_matches_mode'),
        ),
        migrations.RunPython(mark_kinds, clear_kinds),
    ]
