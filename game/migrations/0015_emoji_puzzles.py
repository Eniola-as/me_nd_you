"""Emoji Decoder's puzzles (owner, 2026-11-28).

A new table, filled from the owner's file data/emoji_puzzles.tsv (122
puzzles). Adding only: nothing else changes. A puzzle whose emoji is
already there is left as it is. The build log shows the counts (122:
easy 38, medium 45, hard 39). A hint that gives away its own answer or
an alternative (ignoring case, accents, punctuation and spaces) stops the
load before anything is added. Reversing removes the table.
"""

import csv
from collections import Counter
from pathlib import Path

from django.db import migrations, models

from game.emoji import DIFFICULTIES, hint_leaks

PUZZLES = Path(__file__).resolve().parent.parent / "data" / "emoji_puzzles.tsv"


def read_rows():
    with PUZZLES.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t"))


def _alternatives(row):
    return [alt.strip() for alt in row["alternatives"].split("|") if alt.strip()]


def _counts(difficulties):
    counts = Counter(difficulties)
    return ", ".join(f"{value} {counts[value]}" for value, _ in DIFFICULTIES)


def load_puzzles(apps, schema_editor):
    EmojiPuzzle = apps.get_model("game", "EmojiPuzzle")
    rows = read_rows()
    leaks = [f"{row['emoji']} {row['answer']}: {', '.join(found)}"
             for row in rows if (found := hint_leaks(row["answer"], _alternatives(row), row["hint"]))]
    if leaks:
        raise ValueError("Emoji puzzle hints give their answers away: " + "; ".join(leaks))
    have = set(EmojiPuzzle.objects.values_list("emoji", flat=True))
    new = [
        EmojiPuzzle(
            emoji=row["emoji"], answer=row["answer"],
            alternatives=_alternatives(row),
            category=row["category"], difficulty=row["difficulty"], hint=row["hint"],
            level=row["level"], audience=row["audience"],
        )
        for row in rows if row["emoji"] not in have
    ]
    EmojiPuzzle.objects.bulk_create(new)
    # Always in the build log, so the deploy can be checked.
    bank = _counts(EmojiPuzzle.objects.values_list("difficulty", flat=True))
    print(f"\n  Emoji puzzles: {EmojiPuzzle.objects.count()} in the bank ({bank}); "
          f"{len(rows)} expected ({_counts(row['difficulty'] for row in rows)}).")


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
