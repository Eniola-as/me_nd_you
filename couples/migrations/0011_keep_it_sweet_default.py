"""New members start at Spicy: "Keep it sweet" off (owner, 2026-11-28).

Only the default changes, for members added from now on. No stored value
changes: members keep the setting they have. Reversing restores the Sweet
default.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('couples', '0010_spaces'),
    ]

    operations = [
        migrations.AlterField(
            model_name='membership',
            name='comfort',
            field=models.CharField(choices=[('sweet', 'Sweet'), ('spicy', 'Spicy')], db_default='spicy', default='spicy', max_length=10),
        ),
    ]
