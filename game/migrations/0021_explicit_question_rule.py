"""The rule for explicit questions (owner, 2026-12-03): a question with
category "explicit" is only ever Spicy, couples only, and a Spicy Only card
or a truth in Truth or Dare (game.models.EXPLICIT_ONLY_SPICY_ONLY_OR_TRUTHS).
On its own so it changes the table in its own transaction; game 0022 loads
the rows. Depends on couples 0013, the opt-in switch these questions need."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("game", "0020_load_question_pack5"),
        ("couples", "0013_membership_explicit_ok"),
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
    ]
