"""Spaces (owner, 2026-11-27): every space has a type, Couple or Friends,
and a person may be in several spaces: at most one active Couple space, and
never twice in one space. Existing spaces and memberships become Couple
(the column defaults); no row is changed otherwise. The new rules are added
before the old one-space-per-person rule is dropped, as approved. Reversing
restores the old rule (it fails if someone is then in two spaces)."""

from django.conf import settings
from django.db import migrations, models

KINDS = [("couple", "Couple"), ("friends", "Friends")]


class Migration(migrations.Migration):

    dependencies = [
        ("couples", "0009_membership_save_answers"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="couple",
            name="kind",
            field=models.CharField(choices=KINDS, db_default="couple", default="couple", max_length=10),
        ),
        migrations.AddField(
            model_name="membership",
            name="last_opened_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="membership",
            name="space_kind",
            field=models.CharField(choices=KINDS, db_default="couple", default="couple", max_length=10),
        ),
        migrations.AddConstraint(
            model_name="membership",
            constraint=models.UniqueConstraint(condition=models.Q(("left_at__isnull", True)),
                                               fields=("user", "couple"), name="couples_membership_once_per_space"),
        ),
        migrations.AddConstraint(
            model_name="membership",
            constraint=models.UniqueConstraint(condition=models.Q(("left_at__isnull", True), ("space_kind", "couple")),
                                               fields=("user",),
                                               name="couples_membership_one_couple_space_per_user"),
        ),
        # Last: the old rule goes only once the new ones are in place.
        migrations.RemoveConstraint(
            model_name="membership",
            name="couples_membership_one_active_couple_per_user",
        ),
    ]
