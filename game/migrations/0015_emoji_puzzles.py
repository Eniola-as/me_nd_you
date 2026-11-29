"""Emoji Decoder's puzzles (owner, 2026-11-28).

A new table, filled from the owner's file data/emoji_puzzles.tsv (514
puzzles). Adding only: nothing else changes. A puzzle whose emoji is
already there is left as it is. The build log shows the counts against
the expected ones (514: easy 184, medium 218, hard 112). Two things stop
the load before anything is added: a hint that gives away its own answer
or an alternative (ignoring case, accents, punctuation and spaces), and
an emoji used twice (ignoring skin tones and variation marks). Reversing
removes the table.
"""

import csv
from collections import Counter
from pathlib import Path

from django.db import migrations, models

from game.emoji import DIFFICULTIES, emoji_key, hint_leaks

PUZZLES = Path(__file__).resolve().parent.parent / "data" / "emoji_puzzles.tsv"
# The owner's file (2026-11-28): fixed here, so a short or changed file shows in the build log.
EXPECTED = {"easy": 184, "medium": 218, "hard": 112}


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
    by_key = {}
    for line, row in enumerate(rows, start=2):  # Line 1 is the header.
        by_key.setdefault(emoji_key(row["emoji"]), []).append(f"line {line} {row['emoji']} {row['answer']}")
    twice = [" and ".join(found) for found in by_key.values() if len(found) > 1]
    if twice:
        raise ValueError("Emoji puzzles used twice (skin tones and variation marks aside): " + "; ".join(twice))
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
    expected = ", ".join(f"{value} {EXPECTED[value]}" for value, _ in DIFFICULTIES)
    print(f"\n  Emoji puzzles: {EmojiPuzzle.objects.count()} in the bank ({bank}); "
          f"{sum(EXPECTED.values())} expected ({expected}).")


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
