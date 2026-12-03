"""Load the 60 "explicit" rows of the owner's question pack 5 (owner,
2026-12-03), held back by game 0020 until the both-partner opt-in existed
(couples 0013, play.comfort). Data: data/questions_pack5_intimacy.tsv.

- Each row is "spicy|truth": a card in Spicy Only and a truth in Truth or
  Dare, 120 cards. They reach a game only while both members of a couple
  space have explicit questions on and the space plays at Spicy
  (play.cards); never in a friends space or the Daily Question.
- The guard (owner's condition, 2026-12-03): an explicit row that would go
  anywhere but Spicy Only or a truth, or that isn't Spicy and couples only,
  stops the load; and the database refuses such a question at any time
  (game_question_explicit_only_spicy_or_truths), so Saved answers, which
  keep only Questions cards, can never hold one.
- The same checks as pack 5 (game 0020) for everything else.

ROLLBACK WARNING: once this has run, a code-only rollback is NOT safe: the
older code has no explicit filter, so these questions would reach every
couple at Spicy. Reverse this migration first (it removes exactly these
rows), then roll the code back.

No existing question is edited. Running it again adds nothing; reversing
removes only these rows."""

import importlib
from collections import Counter

from django.db import migrations, models

_pack5 = importlib.import_module("game.migrations.0020_load_question_pack5")
EXPLICIT = "explicit"
ALLOWED_MODES = {"spicy", "truth"}  # Spicy Only, and a truth in Truth or Dare.
EXPECTED = Counter({("spicy", ""): 60, ("truth", "truth"): 60})


def rows():
    return [row for row in _pack5.read() if row["category"] == EXPLICIT]


def planned():
    out = []
    for row in rows():
        def refuse(why):
            raise ValueError(f"pack5 explicit #{row.get('id')}: {why}")

        modes = _pack5._check(row)  # Text, quotes, values, couples only, never Daily.
        if not set(modes) <= ALLOWED_MODES:
            refuse(f"explicit questions go only to Spicy Only and truths, not {row['suggested_modes']!r}")
        if row["level"] != "spicy":
            refuse("an explicit question must be Spicy")
        if row["audience"] != "couple_only":
            refuse("an explicit question is for couples only")
        for suggested in modes:
            mode, kind = _pack5.MODES[suggested]
            out.append({"text": row["text"], "mode": mode, "kind": kind, "level": row["level"],
                        "audience": row["audience"], "depth": None, "category": EXPLICIT,
                        "stage": row["stage"], "refreshable": row.get("refreshable") == "yes"})
    counts = Counter((row["mode"], row["kind"]) for row in out)
    if counts != EXPECTED:
        raise ValueError(f"pack5 explicit: {dict(counts)} planned, {dict(EXPECTED)} expected")
    return out


def load(apps, schema_editor):
    Question = apps.get_model("game", "Question")
    planned_rows = planned()
    have = set(Question.objects.filter(category=EXPLICIT).values_list("mode", "kind", "text"))
    Question.objects.bulk_create(
        [Question(**row) for row in planned_rows if (row["mode"], row["kind"], row["text"]) not in have],
        batch_size=500)
    counts = Counter(Question.objects.filter(category=EXPLICIT).values_list("mode", "kind"))
    print(f"\n  Explicit questions: {sum(counts.values())} loaded (spicy {counts[('spicy', '')]}, truths "
          f"{counts[('truth', 'truth')]}); expected 120 (spicy 60, truths 60). Shown only to couples who "
          f"both turn them on.")


def remove(apps, schema_editor):
    Question = apps.get_model("game", "Question")
    for row in planned():
        Question.objects.filter(text=row["text"], mode=row["mode"], kind=row["kind"], category=EXPLICIT).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("game", "0020_load_question_pack5"),
        ("couples", "0013_membership_explicit_ok"),  # The opt-in switch these questions need.
    ]

    operations = [
        migrations.AddConstraint(
            model_name="question",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("category", "explicit"), _negated=True),
                    models.Q(("level", "spicy"), ("audience", "couple_only"),
                             models.Q(models.Q(("kind", ""), ("mode", "spicy")),
                                      models.Q(("kind", "truth"), ("mode", "truth")), _connector="OR")),
                    _connector="OR"),
                name="game_question_explicit_only_spicy_or_truths"),
        ),
        migrations.RunPython(load, remove),
    ]
