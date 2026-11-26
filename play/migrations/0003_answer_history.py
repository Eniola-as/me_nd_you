"""Saved answer history for Questions (owner, 2026-11-26): new tables only,
empty until a couple turns saving on. Reversing drops them."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('couples', '0009_membership_save_answers'),
        ('play', '0002_couple_mode'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='AnswerRecord',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('card', models.CharField(max_length=40)),
                ('question', models.TextField()),
                ('level', models.CharField(choices=[('sweet', 'Sweet'), ('spicy', 'Spicy')], max_length=10)),
                ('revealed_at', models.DateTimeField(auto_now_add=True)),
                ('couple', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='answer_records', to='couples.couple')),
            ],
        ),
        migrations.CreateModel(
            name='SavedAnswer',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('body', models.TextField()),
                ('author', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('record', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='answers', to='play.answerrecord')),
            ],
        ),
        migrations.CreateModel(
            name='SavedReaction',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('emoji', models.CharField(max_length=32)),
                ('answer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='reactions', to='play.savedanswer')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddIndex(
            model_name='answerrecord',
            index=models.Index(fields=['couple', '-revealed_at'], name='play_answer_record_list'),
        ),
        migrations.AddConstraint(
            model_name='savedanswer',
            constraint=models.UniqueConstraint(fields=('record', 'author'), name='play_one_saved_answer_each'),
        ),
        migrations.AddConstraint(
            model_name='savedreaction',
            constraint=models.UniqueConstraint(fields=('answer', 'user'), name='play_one_saved_reaction_each'),
        ),
    ]
