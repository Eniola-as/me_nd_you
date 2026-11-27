"""Spaces checkpoint 2: every service that acts on a space is told which
space, and refuses one the user isn't an active member of. Space A is Ann
and Ben's, space B is Cy and Dee's; Ann asks each service about B and
nothing of B's is read or changed."""

from unittest import mock

from django.test import TestCase

from chat.tests import make_couple, with_chat_key
from couples import services as couples
from couples.models import Invitation, Membership
from game.levels import SWEET
from game.models import CustomQuestion
from notifications import services as notifications
from notifications.models import Notification
from play import comfort, history, modes
from play import services as play
from play.models import AnswerRecord, CoupleMode, GameRoom


@with_chat_key
class OtherSpaceTests(TestCase):
    def setUp(self):
        self.a, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.b, (self.cy, self.dee) = make_couple("cy@example.com", "dee@example.com")
        patcher = mock.patch("play.modes.notify")
        patcher.start()
        self.addCleanup(patcher.stop)

    def b_mode(self):
        row = CoupleMode.objects.filter(couple=self.b).first()
        return (row.mode, row.pending_mode, row.version) if row else None

    def test_the_game_room_service(self):
        with self.assertRaises(play.Forbidden):
            play.room_for(self.ann, self.b, "questions", "questions")
        self.assertFalse(GameRoom.objects.filter(couple=self.b).exists())
        # Her own space still works.
        self.assertEqual(play.room_for(self.ann, self.a, "questions", "questions").couple, self.a)

    def test_the_mode_service(self):
        with self.assertRaises(modes.Forbidden):
            modes.start(self.ann, self.b, "truth")
        self.assertIsNone(self.b_mode())
        version = modes.start(self.cy, self.b, "truth")["version"]
        for call in [lambda: modes.request_switch(self.ann, self.b, "would", version),
                     lambda: modes.respond(self.ann, self.b, True, version),
                     lambda: modes.cancel(self.ann, self.b, version)]:
            with self.assertRaises(modes.Forbidden):
                call()
        self.assertEqual(self.b_mode(), ("truth", "", version))
        self.assertIsNone(modes.current_mode(self.ann, self.b))
        self.assertEqual(modes.page_context(self.ann, self.b), {"mode_state": None})
        self.assertEqual(modes.current_mode(self.cy, self.b), "truth")

    def test_the_comfort_level(self):
        with self.assertRaises(comfort.LevelError):
            comfort.set_level(self.ann, self.b, SWEET)
        self.assertEqual(set(Membership.objects.filter(couple=self.b).values_list("comfort", flat=True)),
                         {"spicy"})
        self.assertEqual(Membership.objects.get(user=self.ann).comfort, "spicy")

    def test_custom_question_review(self):
        question = CustomQuestion.objects.create(space=self.b, text="Theirs?", mode="questions", author=None)
        CustomQuestion.objects.create(space=self.a, text="Hers?", mode="questions", author=self.ann)
        self.assertEqual(list(comfort.reviewable_questions(self.ann, self.b)), [])
        self.assertEqual(comfort.review_questions(self.ann, self.b, {question.pk: SWEET}), 0)
        question.refresh_from_db()
        self.assertIsNone(question.level)
        self.assertEqual(list(comfort.reviewable_questions(self.cy, self.b)), [question])

    def test_saved_answers(self):
        record = AnswerRecord.objects.create(couple=self.b, card="q:1", question="x", level=SWEET)
        # Space A has its own saved card and choices, so acting on A by
        # mistake would show.
        own = AnswerRecord.objects.create(couple=self.a, card="q:2", question="y", level=SWEET)
        history.set_saving(self.ann, self.b, True)
        self.assertFalse(Membership.objects.filter(save_answers=True).exists())
        Membership.objects.filter(user__in=[self.ben, self.dee]).update(save_answers=True)
        self.assertEqual(history.choices(self.ann, self.b), {"mine": False, "partner": False})
        self.assertEqual(history.choices(self.cy, self.b), {"mine": False, "partner": True})
        self.assertEqual(history.records_for(self.ann, self.b), ([], False))
        self.assertFalse(history.delete_record(self.ann, self.b, record.pk))
        self.assertFalse(history.delete_record(self.ann, self.b, own.pk))  # Not B's card.
        self.assertEqual(history.delete_all(self.ann, self.b), 0)
        self.assertEqual(set(AnswerRecord.objects.values_list("pk", flat=True)), {record.pk, own.pk})

    def test_invitations_and_closing(self):
        # Room for one more in each space, and a pending invitation in each.
        Membership.objects.filter(user__in=[self.ben, self.dee]).update(left_at="2026-11-01T00:00:00Z")
        token = couples.create_invitation(self.cy, self.b)
        couples.create_invitation(self.ann, self.a)
        for call in [lambda: couples.create_invitation(self.ann, self.b),
                     lambda: couples.revoke_invitations(self.ann, self.b),
                     lambda: couples.close_couple(self.ann, self.b)]:
            with self.assertRaises(couples.NotInCouple):
                call()
        self.assertIsNone(couples.pending_invitation(self.ann, self.b))
        self.assertIsNone(couples.partner_in(self.ann, self.b))
        self.assertEqual(couples.pending_invitation(self.cy, self.b),
                         Invitation.objects.get(token_hash=couples.hash_token(token)))
        self.b.refresh_from_db()
        self.assertIsNone(self.b.closed_at)
        self.assertEqual(couples.redeem_invitation(self.dee, token), self.b)

    def test_notifications(self):
        Notification.objects.create(user=self.cy, couple=self.b, kind="chat")
        Notification.objects.create(user=self.ann, couple=self.a, kind="chat")
        self.assertEqual(notifications.recent(self.ann, self.b), [])
        self.assertEqual(notifications.unread_count(self.ann, self.b), 0)
        self.assertEqual(notifications.unread_count(self.ann, self.a), 1)
        self.assertEqual(notifications.unread_count(self.ann), 1)
        self.assertEqual(notifications.unread_count(self.cy, self.b), 1)

    def test_a_space_she_has_left_is_refused_too(self):
        Membership.objects.filter(user=self.ann).update(left_at="2026-11-01T00:00:00Z")
        with self.assertRaises(play.Forbidden):
            play.room_for(self.ann, self.a, "questions", "questions")
        with self.assertRaises(modes.Forbidden):
            modes.start(self.ann, self.a, "truth")
