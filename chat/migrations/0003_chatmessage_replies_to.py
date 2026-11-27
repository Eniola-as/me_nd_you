"""Replies to a chat message (owner, 2026-11-27): one nullable column
holding the earlier message's id, never its text. Existing messages get none.
Reversing drops only the column."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('chat', '0002_chatreaction'),
    ]

    operations = [
        migrations.AddField(
            model_name='chatmessage',
            name='replies_to',
            field=models.BigIntegerField(blank=True, null=True),
        ),
    ]
