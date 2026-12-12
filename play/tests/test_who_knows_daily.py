"""Who Knows Who Best, CP6: which saved Daily answers may become questions
(docs/WHO_KNOWS_PLAN.md §6), the per-person switch, its Settings text, and
"Download my data".

A Daily answer is used only while all of these are true: it's a saved
Daily Question answer (saved only while both have "Save our answers" on,
after both answered and saw the reveal); it's from this space; its author
is still here and has turned on "Use my saved Daily answers in Who Knows
Who Best" (off by default; the other person sees it); and it's 3 to 60
characters. Never an unsaved answer, another space's, one whose author
has the switch off, an explicit question's, a Questions card's, or one
that was deleted. Turning saving or the switch off takes them out of
future games at once."""

import datetime
import json
import uuid
from unittest import mock

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts.consents import CONSENT_KINDS, record_consents
from accounts.export import export_for
from chat import crypto
from chat.tests import make_couple, with_chat_key
from couples.access import space_url
from couples.models import FRIENDS, Couple, Membership
from game.levels import SPICY, SWEET
from play import history, modes, services
from play import who_knows_daily as daily
from play.cards import cards_for
from play.models import AnswerRecord, RoomEvent, SavedAnswer

from .test_who_knows_play import make_bank

QUESTION = "What's your dream holiday?"


@with_chat_key
class Setup(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        for user in (self.ann, self.ben):
            record_consents(user, CONSENT_KINDS)
            history.set_saving(user, self.couple, True)
            daily.set_choice(user, self.couple, True)
        self.slot = {m.user_id: str(m.slot) for m in self.couple.memberships.all()}

    def saved_day(self, ann="A quiet beach", ben="Mountains", couple=None, card="d:1", level=SWEET,
                  authors=None, question=QUESTION):
        couple = couple or self.couple
        record = AnswerRecord.objects.create(couple=couple, card=card, question=crypto.encrypt(question),
                                             level=level)
        AnswerRecord.objects.filter(pk=record.pk).update(
            revealed_at=datetime.datetime(2026, 11, 3, 12, tzinfo=datetime.timezone.utc))
        users = authors or (self.ann, self.ben)
        return {user: SavedAnswer.objects.create(record=record, author=user, body=crypto.encrypt(text))
                for user, text in zip(users, (ann, ben))}

    def answers(self, couple=None):
        return sorted(card["answer"] for card in daily.cards(couple or self.couple))


class EligibilityTests(Setup):
    def test_each_persons_own_saved_daily_answers_as_spotlight_cards(self):
        saved = self.saved_day()
        cards = {card["key"]: card for card in daily.cards(self.couple)}
        mine = cards[f"wd:{saved[self.ann].pk}"]
        self.assertEqual(mine, {
            "key": f"wd:{saved[self.ann].pk}", "round": "daily", "author": self.slot[self.ann.pk],
            "difficulty": "medium", "category": "Daily Question", "text": QUESTION, "date": "3 Nov",
            "answer": "A quiet beach", "options": [],
        })
        self.assertEqual(cards[f"wd:{saved[self.ben].pk}"]["author"], self.slot[self.ben.pk])
        self.assertEqual(daily.card(self.couple, mine["key"]), mine)

    def test_never_while_either_has_saving_off(self):
        self.saved_day()
        history.set_saving(self.ben, self.couple, False)
        self.assertEqual(daily.cards(self.couple), [])

    def test_never_from_someone_with_the_switch_off(self):
        saved = self.saved_day()
        daily.set_choice(self.ben, self.couple, False)
        self.assertEqual(self.answers(), ["A quiet beach"])
        self.assertIsNone(daily.card(self.couple, f"wd:{saved[self.ben].pk}"))  # Gone from a game at once.

    def test_the_switch_is_off_by_default(self):
        other, (cara, dan) = make_couple("cara@example.com", "dan@example.com")
        self.assertEqual(daily.choices(cara, other), {"mine": False, "partner": False})
        for user in (cara, dan):
            history.set_saving(user, other, True)
        self.saved_day(couple=other, authors=(cara, dan))
        self.assertEqual(daily.cards(other), [])

    def test_never_from_another_space(self):
        friends = Couple.objects.create(kind=FRIENDS)
        Membership.objects.create(couple=friends, user=self.ann, slot=1, space_kind=FRIENDS)
        cara = make_couple("cara@example.com", "dan@example.com")[1][0]
        Membership.objects.filter(user=cara).update(left_at=timezone.now())
        Membership.objects.create(couple=friends, user=cara, slot=2, space_kind=FRIENDS)
        for user in (self.ann, cara):
            history.set_saving(user, friends, True)
            daily.set_choice(user, friends, True)
        saved = self.saved_day(couple=friends, authors=(self.ann, cara))
        self.assertEqual(daily.cards(self.couple), [])
        self.assertIsNone(daily.card(self.couple, f"wd:{saved[self.ann].pk}"))
        self.assertEqual(len(daily.cards(friends)), 2)

    def test_never_a_questions_card_or_an_explicit_or_spicy_ones(self):
        self.saved_day(card="q:12")  # Questions, not the Daily Question.
        self.saved_day(card="d:2", level=SPICY)  # Only Sweet Daily answers: never an explicit question's.
        self.assertEqual(daily.cards(self.couple), [])

    def test_never_one_that_was_deleted(self):
        saved = self.saved_day()
        record = saved[self.ann].record
        history.delete_record(self.ann, self.couple, record.pk)
        self.assertEqual(daily.cards(self.couple), [])
        self.assertIsNone(daily.card(self.couple, f"wd:{saved[self.ann].pk}"))

    def test_never_someone_who_left(self):
        self.saved_day()
        Membership.objects.filter(couple=self.couple, user=self.ben).update(left_at=timezone.now())
        self.assertEqual(daily.cards(self.couple), [])  # Saving needs both here, too.

    def test_only_3_to_60_characters_and_never_edited(self):
        self.saved_day(ann="ok", ben="x" * 61, card="d:1")
        self.saved_day(ann="abc", ben="y" * 60, card="d:2")
        self.saved_day(ann="  Two  spaces  ", ben="  ", card="d:3")
        self.assertEqual(self.answers(), ["  Two  spaces  ", "abc", "y" * 60])

    def test_never_one_that_cant_be_read(self):
        self.saved_day()
        with override_settings(CHAT_ENCRYPTION_KEYS=[]):  # The key is gone.
            self.assertEqual(daily.cards(self.couple), [])

    def test_a_bad_key_is_none(self):
        for key in ("", "wd:", "wd:x", "w:1", "wd:999999", None):
            self.assertIsNone(daily.card(self.couple, key))

    def test_the_games_card_source_has_them(self):
        make_bank()
        saved = self.saved_day()
        source = cards_for(self.couple, "who_knows")
        keys = {card["key"] for card in source.all()}
        self.assertIn(f"wd:{saved[self.ann].pk}", keys)
        self.assertEqual(source.get(f"wd:{saved[self.ben].pk}")["answer"], "Mountains")
        self.assertIsNone(source.get(f"wd:{saved[self.ben].pk}x"))


class SwitchTests(Setup):
    def test_each_sees_both_choices(self):
        daily.set_choice(self.ben, self.couple, False)
        self.assertEqual(daily.choices(self.ann, self.couple), {"mine": True, "partner": False})
        self.assertEqual(daily.choices(self.ben, self.couple), {"mine": False, "partner": True})

    def page(self, user):
        client = Client()
        client.force_login(user)
        return client, client.get(f"{space_url(self.couple)}settings/").content.decode()

    def test_settings_shows_it_only_while_saving_is_on(self):
        _, html = self.page(self.ann)
        self.assertIn("Use my saved Daily answers in Who Knows Who Best", html)
        self.assertIn('value="daily_in_quiz_off"', html)
        self.assertIn('id="daily-in-quiz"', html)
        history.set_saving(self.ben, self.couple, False)
        _, html = self.page(self.ann)
        # (Its name stays in the "Download my data" description; the switch itself goes.)
        self.assertNotIn('id="daily-in-quiz"', html)
        self.assertNotIn('value="daily_in_quiz_', html)

    def test_turning_it_on_and_off_from_settings(self):
        daily.set_choice(self.ann, self.couple, False)
        client, html = self.page(self.ann)
        self.assertIn('value="daily_in_quiz_on"', html)
        url = space_url(self.couple)
        client.post(url, {"action": "daily_in_quiz_on", "next": f"{url}settings/"})
        self.assertTrue(daily.choices(self.ann, self.couple)["mine"])
        client.post(url, {"action": "daily_in_quiz_off", "next": f"{url}settings/"})
        self.assertFalse(daily.choices(self.ann, self.couple)["mine"])
        self.assertTrue(daily.choices(self.ben, self.couple)["mine"])  # Only your own.

    def test_the_download_has_your_choice(self):
        daily.set_choice(self.ben, self.couple, False)
        for user, on in ((self.ann, True), (self.ben, False)):
            data = json.loads(json.dumps(export_for(user), default=str))
            space = next(s for s in data["spaces"] if s["kind"] == "couple")
            self.assertIs(space["your_daily_answers_in_who_knows_choice"], on)


@mock.patch("play.modes.notify")
class PlayTests(Setup):
    """Played through the room service."""

    def test_a_daily_question_is_guessed_judged_and_never_seen_early(self, _):
        make_bank()
        self.saved_day(ann="A quiet beach", ben="Snowy mountains")
        modes.start(self.ann, self.couple, "who_knows")
        room = services.room_for(self.ann, self.couple, "who_knows", "who_knows")
        services.apply_action(self.ann, room.pk, "start", room.version, str(uuid.uuid4()))
        users = {self.slot[self.ann.pk]: self.ann, self.slot[self.ben.pk]: self.ben}
        seen = []
        while True:
            room.refresh_from_db()
            state = room.state
            current = state["current"]
            if current.get("daily"):
                break
            subject = users[current["subject"]]
            guesser = self.ben if subject == self.ann else self.ann
            for user, payload in ((subject, {"answer": 0}), (guesser, {"guess": 0})):
                room.refresh_from_db()
                services.apply_action(user, room.pk, "submit", room.version, str(uuid.uuid4()),
                                      {"card": current["key"], **payload})
            room.refresh_from_db()
            services.apply_action(self.ann, room.pk, "next", room.version, str(uuid.uuid4()))
        subject = users[current["subject"]]
        guesser = self.ben if subject == self.ann else self.ann
        answer = "A quiet beach" if subject == self.ann else "Snowy mountains"
        for user in (self.ann, self.ben):
            seen.append(json.dumps(services.snapshot(room, user)))
        services.apply_action(guesser, room.pk, "submit", room.version, str(uuid.uuid4()),
                              {"card": current["key"], "text": "No idea"})
        room.refresh_from_db()
        self.assertEqual(room.state["phase"], "judging")
        for text in seen:
            self.assertNotIn(answer, text)
        judging = services.snapshot(room, subject)["state"]["judging"]
        self.assertEqual((judging["answer_text"], judging["can_judge"]), (answer, True))
        with self.assertRaises(services.Invalid):
            services.apply_action(guesser, room.pk, "judge", room.version, str(uuid.uuid4()), {"got_it": True})
        team = room.state["team"]
        services.apply_action(subject, room.pk, "judge", room.version, str(uuid.uuid4()), {"got_it": True})
        room.refresh_from_db()
        self.assertEqual((room.state["phase"], room.state["team"]), ("reveal", team + 2))
        # The room's history keeps no answer, pick, guess or Got it: only the
        # state holds them, until the game moves past them (owner, 2026-12-13).
        events = RoomEvent.objects.filter(room=room, kind__in=("submit", "judge"))
        self.assertTrue(events.exists())
        self.assertEqual({json.dumps(e.payload) for e in events}, {"{}"})
