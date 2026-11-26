"""Each member's "Save our answers" choice (owner, 2026-11-26), off for
everyone, so nothing is saved until both partners turn it on. Reversing
removes only the field."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('couples', '0008_membership_comfort'),
    ]

    operations = [
        migrations.AddField(
            model_name='membership',
            name='save_answers',
            field=models.BooleanField(db_default=False, default=False),
        ),
    ]
