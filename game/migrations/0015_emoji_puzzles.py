"""Emoji Decoder's puzzles (owner, 2026-11-28).

A new table, filled from the owner's file data/emoji_puzzles.tsv (122
puzzles). Adding only: nothing else changes. A puzzle whose emoji is
already there is left as it is. The build log shows the count (122
expected). Reversing removes the table.
"""

import csv
from pathlib import Path

from django.db import migrations, models

PUZZLES = Path(__file__).resolve().parent.parent / "data" / "emoji_puzzles.tsv"


def load_puzzles(apps, schema_editor):
    EmojiPuzzle = apps.get_model("game", "EmojiPuzzle")
    with PUZZLES.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    have = set(EmojiPuzzle.objects.values_list("emoji", flat=True))
    new = [
        EmojiPuzzle(
            emoji=row["emoji"], answer=row["answer"],
            alternatives=[alt.strip() for alt in row["alternatives"].split("|") if alt.strip()],
            category=row["category"], difficulty=row["difficulty"], hint=row["hint"],
            level=row["level"], audience=row["audience"],
        )
        for row in rows if row["emoji"] not in have
    ]
    EmojiPuzzle.objects.bulk_create(new)
    # Always in the build log, so the deploy can be checked.
    print(f"\n  Emoji puzzles: {EmojiPuzzle.objects.count()} in the bank, {len(rows)} expected.")


class Migration(migrations.Migration):

    dependencies = [
        ('game', '0014_question_audience'),
    ]

    operations = [
        migrations.CreateModel(
            name='EmojiPuzzle',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('emoji', models.CharField(max_length=64, unique=True)),
                ('answer', models.CharField(max_length=120)),
                ('alternatives', models.JSONField(blank=True, default=list)),
                ('category', models.CharField(max_length=40)),
                ('difficulty', models.CharField(choices=[('easy', 'Easy'), ('medium', 'Medium'), ('hard', 'Hard')], max_length=10)),
                ('hint', models.CharField(max_length=200)),
                ('level', models.CharField(choices=[('sweet', 'Sweet'), ('spicy', 'Spicy')], db_default='spicy', default='spicy', max_length=10)),
                ('audience', models.CharField(choices=[('couple_only', 'Couples only'), ('friends_ok', 'Friends too')], db_default='couple_only', default='couple_only', max_length=12)),
            ],
        ),
        # Reversing drops the table, so there is nothing to undo here.
        migrations.RunPython(load_puzzles, migrations.RunPython.noop),
    ]
