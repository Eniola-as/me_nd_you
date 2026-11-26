"""Each member's comfort level (owner, 2026-10-28). Members from before this
start at Spicy, so their games don't change; members added afterwards start at
Sweet. Reversing removes only the field."""

from django.db import migrations, models

LEVELS = [("sweet", "Sweet"), ("spicy", "Spicy")]


class Migration(migrations.Migration):

    dependencies = [
        ("couples", "0007_couple_closed_reason"),
    ]

    operations = [
        # Existing rows take the default they're added with...
        migrations.AddField(
            model_name="membership",
            name="comfort",
            field=models.CharField(choices=LEVELS, db_default="spicy", default="spicy", max_length=10),
        ),
        # ...and new members get Sweet.
        migrations.AlterField(
            model_name="membership",
            name="comfort",
            field=models.CharField(choices=LEVELS, db_default="sweet", default="sweet", max_length=10),
        ),
    ]
