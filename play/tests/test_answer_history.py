"""Saved answer history for Questions (owner, 2026-11-26). Off by default;
a revealed card is saved only while both partners have "Save our answers"
on. Turning it off stops saving and keeps what's saved. A record holds the
question's text, its level, both answers with their authors and the emoji
reactions, encrypted at rest with the chat keys (chat.crypto): never
stored readable, and nothing is saved without a key. Lone answers are
still deleted unseen on Next, and Spicy Only is never saved."""

import uuid
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings

from chat import crypto
from chat.tests import make_couple, with_chat_key
from couples.models import Membership
from game.levels import SPICY, SWEET
from game.models import CustomQuestion, Question
from play import history, modes, services
from play.cards import card_for_question
from play.models import AnswerRecord, GameRoom, RoomEvent, SavedAnswer, SavedReaction


class HistorySetup(TestCase):
    mode = "questions"

    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        patcher = mock.patch("play.modes.notify")
        patcher.start()
        self.addCleanup(patcher.stop)
        modes.start(self.ann, self.couple, self.mode)
        self.room = services.room_for(self.ann, self.couple, "answer_reveal", self.mode)

    def both_on(self):
        history.set_saving(self.ann, self.couple, True)
        history.set_saving(self.ben, self.couple, True)

    def act(self, user, action, **payload):
        self.room.refresh_from_db()
        services.apply_action(user, self.room.pk, action, self.room.version, str(uuid.uuid4()), payload)
        self.room.refresh_from_db()

    def card(self):
        return self.room.state["current"]

    def reveal(self, ann="Ann's answer", ben="Ben's answer"):
        key = self.card()["key"]
        self.act(self.ann, "answer", card=key, text=ann)
        self.act(self.ben, "answer", card=key, text=ben)
        return key

    def answers(self, record):
        return {a.author.email: crypto.decrypt(a.body) for a in record.answers.select_related("author")}


@with_chat_key
class SettingTests(HistorySetup):
    def test_off_by_default_for_new_members(self):
        self.assertEqual(list(Membership.objects.filter(couple=self.couple).values_list("save_answers", flat=True)),
                         [False, False])
        self.assertFalse(history.saving_on(self.couple.pk))

    def test_on_only_while_both_have_it_on(self):
        history.set_saving(self.ann, self.couple, True)
        self.assertFalse(history.saving_on(self.couple.pk))
        history.set_saving(self.ben, self.couple, True)
        self.assertTrue(history.saving_on(self.couple.pk))
        history.set_saving(self.ann, self.couple, False)
        self.assertFalse(history.saving_on(self.couple.pk))

    def test_each_partner_sees_both_choices(self):
        history.set_saving(self.ben, self.couple, True)
        self.assertEqual(history.choices(self.ann, self.couple), {"mine": False, "partner": True})
        self.assertEqual(history.choices(self.ben, self.couple), {"mine": True, "partner": False})

    def test_a_partner_who_left_never_counts(self):
        self.both_on()
        Membership.objects.filter(user=self.ben).update(left_at="2026-11-26T00:00:00Z")
        self.assertFalse(history.saving_on(self.couple.pk))


@with_chat_key
class SavingTests(HistorySetup):
    def test_nothing_is_saved_while_off(self):
        self.reveal()
        history.set_saving(self.ann, self.couple, True)
        self.act(self.ann, "next")
        self.reveal()
        self.assertEqual(AnswerRecord.objects.count(), 0)

    def test_a_revealed_card_is_saved_with_both_answers_and_its_authors(self):
        self.both_on()
        text = self.card()["text"]
        self.reveal()
        record = AnswerRecord.objects.get()
        self.assertEqual(record.couple, self.couple)
        self.assertEqual(crypto.decrypt(record.question), text)
        self.assertEqual(self.answers(record), {"ann@example.com": "Ann's answer", "ben@example.com": "Ben's answer"})

    def test_nothing_is_stored_readable(self):
        self.both_on()
        text = self.card()["text"]
        self.reveal()
        record = AnswerRecord.objects.get()
        self.assertNotIn(text, record.question)
        for answer in SavedAnswer.objects.all():
            self.assertNotIn("answer", answer.body)
        self.assertNotIn("answer", str(list(RoomEvent.objects.values_list("payload", flat=True))))

    def test_a_lone_answer_is_never_saved(self):
        self.both_on()
        self.act(self.ann, "answer", card=self.card()["key"], text="Only mine")
        self.act(self.ben, "next")
        self.assertEqual(AnswerRecord.objects.count(), 0)

    def test_a_changed_answer_is_saved_as_revealed(self):
        self.both_on()
        key = self.card()["key"]
        self.act(self.ann, "answer", card=key, text="First try")
        self.act(self.ann, "answer", card=key, text="Second try")
        self.act(self.ben, "answer", card=key, text="Ben's")
        self.assertEqual(self.answers(AnswerRecord.objects.get())["ann@example.com"], "Second try")

    def test_turning_it_off_stops_saving_and_keeps_what_was_saved(self):
        self.both_on()
        self.reveal()
        history.set_saving(self.ben, self.couple, False)
        self.act(self.ann, "next")
        self.reveal()
        self.assertEqual(AnswerRecord.objects.count(), 1)

    def test_each_reveal_is_its_own_record(self):
        self.both_on()
        self.reveal()
        self.act(self.ann, "next")
        self.reveal("Again", "Again too")
        self.assertEqual(AnswerRecord.objects.count(), 2)

    @override_settings(CHAT_ENCRYPTION_KEYS=[])
    def test_without_a_key_nothing_is_saved_and_the_game_goes_on(self):
        self.both_on()
        with self.assertLogs("play.history", "WARNING"):
            self.reveal()
        self.assertEqual(self.room.state["phase"], "revealed")
        self.assertEqual(AnswerRecord.objects.count(), 0)
        self.assertEqual(SavedAnswer.objects.count(), 0)


@with_chat_key
class LevelTests(HistorySetup):
    def test_a_bank_card_keeps_its_level(self):
        self.both_on()
        key = self.reveal()
        self.assertEqual(AnswerRecord.objects.get().level, Question.objects.get(pk=key[2:]).level)

    def show(self, custom):
        """Put a custom question on screen (the couple plays at Spicy)."""
        GameRoom.objects.filter(pk=self.room.pk).update(state=dict(self.room.state, current=card_for_question(custom)))
        self.room.refresh_from_db()

    def test_an_unreviewed_custom_question_is_saved_as_spicy(self):
        self.both_on()
        self.show(CustomQuestion.objects.create(space=self.couple, text="Ours?", mode="questions", author=self.ann))
        self.reveal()
        record = AnswerRecord.objects.get()
        self.assertEqual((crypto.decrypt(record.question), record.level), ("Ours?", SPICY))

    def test_a_sweet_custom_question_is_saved_as_sweet(self):
        self.both_on()
        self.show(CustomQuestion.objects.create(space=self.couple, text="Sweet?", mode="questions",
                                                author=self.ann, level=SWEET))
        self.reveal()
        self.assertEqual(AnswerRecord.objects.get().level, SWEET)

    def test_a_deleted_custom_question_keeps_its_saved_text(self):
        self.both_on()
        custom = CustomQuestion.objects.create(space=self.couple, text="Gone?", mode="questions",
                                               author=self.ann, level=SWEET)
        self.show(custom)
        self.reveal()
        custom.delete()
        self.assertEqual(crypto.decrypt(AnswerRecord.objects.get().question), "Gone?")


@with_chat_key
class ReactionTests(HistorySetup):
    def setUp(self):
        super().setUp()
        self.both_on()
        self.key = self.reveal()

    def reactions(self):
        return {(r.answer.author.email, r.user.email): r.emoji
                for r in SavedReaction.objects.select_related("answer__author", "user")}

    def test_reactions_are_saved_with_the_record(self):
        self.act(self.ann, "react", card=self.key, target="partner", emoji="😍")
        self.act(self.ben, "react", card=self.key, target="mine", emoji="😂")
        self.assertEqual(self.reactions(), {("ben@example.com", "ann@example.com"): "😍",
                                            ("ben@example.com", "ben@example.com"): "😂"})

    def test_a_changed_or_removed_reaction_follows(self):
        self.act(self.ann, "react", card=self.key, target="partner", emoji="😍")
        self.act(self.ann, "react", card=self.key, target="partner", emoji="🔥")
        self.assertEqual(self.reactions(), {("ben@example.com", "ann@example.com"): "🔥"})
        self.act(self.ann, "react", card=self.key, target="partner", emoji=None)
        self.assertEqual(self.reactions(), {})

    def test_reactions_go_to_this_reveal_only(self):
        self.act(self.ann, "next")
        self.reveal()
        self.act(self.ann, "react", card=self.card()["key"], target="partner", emoji="😍")
        first, second = AnswerRecord.objects.order_by("pk")
        self.assertFalse(SavedReaction.objects.filter(answer__record=first).exists())
        self.assertTrue(SavedReaction.objects.filter(answer__record=second).exists())

    def test_a_later_card_that_isnt_saved_never_touches_the_record(self):
        history.set_saving(self.ben, self.couple, False)
        self.act(self.ann, "next")
        self.reveal()
        self.act(self.ann, "react", card=self.card()["key"], target="partner", emoji="😍")
        self.assertEqual(AnswerRecord.objects.count(), 1)
        self.assertEqual(self.reactions(), {})

    def test_reactions_still_follow_after_saving_is_turned_off(self):
        history.set_saving(self.ann, self.couple, False)
        self.act(self.ben, "react", card=self.key, target="partner", emoji="👍")
        self.assertEqual(self.reactions(), {("ann@example.com", "ben@example.com"): "👍"})

    def test_the_record_link_is_never_sent_to_players(self):
        self.assertNotIn("saved", services.snapshot(self.room, self.ann)["state"])


class HistoryMigrationTests(TransactionTestCase):
    serialized_rollback = True  # Restore the question bank for later tests.
    BEFORE = [("couples", "0008_membership_comfort"), ("play", "0002_couple_mode")]
    AFTER = [("couples", "0009_membership_save_answers"), ("play", "0003_answer_history")]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
        super().tearDown()

    def test_existing_members_start_with_saving_off_and_undoing_removes_only_the_new_parts(self):
        old = self.migrate(self.BEFORE)
        user = get_user_model().objects.create_user(email="ann@example.com", password="a-long-passphrase-1")
        couple = old.get_model("couples", "Couple").objects.create()
        old.get_model("couples", "Membership").objects.create(couple=couple, user_id=user.pk, slot=1)

        new = self.migrate(self.AFTER)
        self.assertEqual(list(new.get_model("couples", "Membership").objects.values_list("save_answers", flat=True)),
                         [False])

        self.migrate(self.BEFORE)
        self.assertNotIn("play_answerrecord", connection.introspection.table_names())
        self.assertEqual(old.get_model("couples", "Membership").objects.count(), 1)


@with_chat_key
class SpicyOnlyTests(HistorySetup):
    mode = "spicy"

    def test_spicy_only_is_never_saved(self):
        self.both_on()
        self.reveal()
        self.assertEqual(AnswerRecord.objects.count(), 0)
