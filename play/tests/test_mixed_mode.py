"""Mixed Mode (owner, 2026-11-26): each card plays its own mode's way, from
stored data (game.card_types), never its text.
- A plain question: both answer privately, then both are revealed.
- Would You Rather: both pick, then both are revealed.
- A truth: its player types an answer (once) or says it out loud.
- A dare or challenge: its player taps Done; the partner says yes or not yet.
Truths, dares and challenges belong to one player at a time and alternate;
the first goes to a random player. Questions and Would You Rather are for
both and use up no turn. Either partner presses Next. Only a card's player
can Skip it: it goes to the end of the deck and the same player gets the
next truth, dare or challenge."""

import importlib
import uuid
from unittest import mock

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase

from accounts.consents import CONSENT_KINDS, record_consents
from chat.tests import make_couple
from game.models import Question
from notifications import services as notifications
from notifications.models import Notification
from play import modes, services
from play.games import ActionInvalid, MixedGame, QuestionsGame, get_game
from play.models import GameRoom, RoomEvent

GAME = MixedGame()
CARDS = [
    {"key": "q1", "text": "Plain question?", "mode": "mixed", "kind": "", "custom": False},
    {"key": "q2", "text": "Dare: reads like a dare but is stored as a question?", "mode": "mixed", "kind": "",
     "custom": False},
    {"key": "t1", "text": "Truth: Tell me a secret.", "mode": "mixed", "kind": "truth", "custom": False},
    {"key": "t2", "text": "Truth: Your first crush?", "mode": "truth", "kind": "truth", "custom": False},
    {"key": "d1", "text": "Dare: Kiss my hand.", "mode": "truth", "kind": "dare", "custom": False},
    {"key": "c1", "text": "Challenge: Hold hands.", "mode": "mixed", "kind": "challenge", "custom": False},
    {"key": "c2", "text": "Plank for a minute.", "mode": "challenge", "kind": "", "custom": False},
    {"key": "w1", "text": "Would you rather tea or coffee?", "mode": "would", "kind": "", "custom": False},
]
BY_KEY = {card["key"]: card for card in CARDS}


def dealt(*keys, turn=1):
    """A game whose deck is `keys` in this order, the first on screen."""
    state = dict(GAME.start(CARDS, 7), deck=list(keys), position=0, turn=turn, first_turn=turn, finished=False,
                 current=BY_KEY[keys[0]], drawn_by=None)
    return GAME._enter(dict(state, turn=turn))


def act(state, slot, action, **payload):
    return GAME.apply(state, action, slot, CARDS, payload=payload)


def view(state, slot):
    return GAME.view(state, slot)


class StartTests(TestCase):
    def test_every_card_in_one_shuffled_deck_and_a_random_first_turn(self):
        state = GAME.start(CARDS, 7)
        self.assertEqual(sorted(state["deck"]), sorted(BY_KEY))
        self.assertEqual({GAME.start(CARDS, seed)["first_turn"] for seed in range(40)}, {1, 2})

    def test_mixed_plays_the_new_game_and_the_shared_deck_no_longer_does(self):
        self.assertEqual(modes.MODE_GAMES["mixed"], "mixed_turns")
        self.assertIsInstance(get_game("mixed_turns"), MixedGame)
        self.assertNotIn("mixed", QuestionsGame.variants)
        self.assertEqual(MixedGame.variants, {"mixed"})


class TypeTests(TestCase):
    def test_the_type_comes_from_stored_data_never_the_text(self):
        self.assertEqual(view(dealt("q2"), 1)["type"], "question")
        for key, expected in [("q1", "question"), ("t1", "truth"), ("t2", "truth"), ("d1", "dare"),
                              ("c1", "challenge"), ("c2", "challenge"), ("w1", "would")]:
            self.assertEqual(view(dealt(key), 1)["type"], expected, key)

    def test_the_card_shows_without_its_prefix(self):
        self.assertEqual(view(dealt("t1"), 1)["current"]["text"], "Tell me a secret.")
        self.assertEqual(view(dealt("c1"), 1)["current"]["text"], "Hold hands.")
        self.assertEqual(view(dealt("d1"), 1)["current"]["text"], "Kiss my hand.")

    def test_each_card_takes_only_its_own_actions(self):
        cases = [
            ("q1", 1, "respond", {"text": "x"}), ("q1", 1, "pick", {"choice": "a"}), ("q1", 1, "done", {}),
            ("t1", 1, "answer", {"text": "x"}), ("t1", 1, "pick", {"choice": "a"}), ("t1", 1, "done", {}),
            ("d1", 1, "answer", {"text": "x"}), ("d1", 1, "respond", {"text": "x"}),
            ("w1", 1, "answer", {"text": "x"}), ("w1", 1, "done", {}),
        ]
        for key, slot, action, payload in cases:
            with self.assertRaises(ActionInvalid, msg=(key, action)):
                act(dealt(key), slot, action, card=key, **payload)


class QuestionCardTests(TestCase):
    def test_both_answer_privately_then_both_are_revealed(self):
        state = act(dealt("q1", "t1"), 1, "answer", card="q1", text="Ann's")
        self.assertTrue(view(state, 2)["partner_answered"])
        self.assertIsNone(view(state, 2)["partner_answer"])
        self.assertNotIn("Ann's", str(view(state, 2)))
        state = act(state, 2, "answer", card="q1", text="Ben's")
        self.assertEqual(view(state, 1)["partner_answer"], "Ben's")
        self.assertEqual(view(state, 2)["phase"], "revealed")
        state = act(state, 2, "react", card="q1", target="partner", emoji="😍")
        self.assertEqual(view(state, 1)["reactions"]["mine"]["partner"], "😍")

    def test_a_question_is_for_both_and_uses_no_turn(self):
        state = dealt("q1", turn=2)
        self.assertTrue(view(state, 1)["for_both"])
        self.assertEqual(state["turn"], 2)


class WouldCardTests(TestCase):
    def test_both_pick_then_both_are_revealed(self):
        state = act(dealt("w1"), 1, "pick", card="w1", choice="a")
        self.assertIsNone(view(state, 2)["partner_pick"])
        self.assertEqual(view(state, 2)["options"], ["Tea", "Coffee"])
        state = act(state, 2, "pick", card="w1", choice="b")
        self.assertEqual((view(state, 1)["partner_pick"], view(state, 2)["partner_pick"]), ("b", "a"))


class TurnCardTests(TestCase):
    def test_truths_dares_and_challenges_alternate_and_questions_dont_count(self):
        state = dealt("t1", "q1", "d1", "w1", "c1", turn=1)
        owners = []
        for _ in range(5):
            owners.append((state["current"]["key"], view(state, 1)["drawn_by_you"], view(state, 2)["drawn_by_you"]))
            if state["position"] < 4:
                state = act(state, 2, "next")
        self.assertEqual(owners, [("t1", True, False), ("q1", False, False), ("d1", False, True),
                                  ("w1", False, False), ("c1", True, False)])

    def test_the_truth_flow(self):
        state = dealt("t1", turn=2)
        with self.assertRaises(ActionInvalid):
            act(state, 1, "respond", card="t1", text="Not mine")
        state = act(state, 2, "respond", card="t1", text="My secret")
        self.assertEqual(view(state, 1)["response"], {"text": "My secret", "aloud": False, "by_you": False})
        state = act(state, 1, "react", card="t1", emoji="😮")
        self.assertEqual(view(state, 2)["reactions"], {"me": None, "partner": "😮"})
        with self.assertRaises(ActionInvalid):
            act(state, 2, "respond", card="t1", aloud=True)  # Once, no editing.

    def test_the_done_flow(self):
        state = dealt("c1", turn=1)
        state = act(state, 1, "done", card="c1")
        state = act(state, 2, "confirm", card="c1", verdict="not_yet")
        self.assertEqual(view(state, 1)["done"], "not_yet")
        state = act(act(state, 1, "done", card="c1"), 2, "confirm", card="c1", verdict="yes")
        self.assertEqual(view(state, 1)["done"], "confirmed")


class NextAndSkipTests(TestCase):
    def test_either_partner_presses_next_and_it_starts_the_card_fresh(self):
        state = act(dealt("q1", "q2"), 1, "answer", card="q1", text="Gone")
        state = act(state, 2, "next")
        self.assertEqual(state["current"]["key"], "q2")
        self.assertNotIn("Gone", str(state))
        self.assertEqual(view(state, 1)["phase"], "answering")

    def test_next_never_waits_on_an_unfinished_card(self):
        state = act(dealt("d1", "t1"), 1, "done", card="d1")
        self.assertEqual(act(state, 2, "next")["current"]["key"], "t1")

    def test_skip_sends_the_card_to_the_end_and_the_same_player_gets_the_next_turn_card(self):
        state = act(dealt("t1", "q1", "d1", turn=1), 1, "skip")
        self.assertEqual(state["deck"], ["q1", "d1", "t1"])
        self.assertEqual(state["current"]["key"], "q1")
        state = act(state, 2, "next")
        self.assertEqual(state["current"]["key"], "d1")
        self.assertTrue(view(state, 1)["drawn_by_you"])

    def test_skipping_straight_onto_another_turn_card_keeps_it_with_the_player(self):
        state = act(dealt("t1", "d1", turn=2), 2, "skip")
        self.assertEqual(state["current"]["key"], "d1")
        self.assertTrue(view(state, 2)["drawn_by_you"])

    def test_only_the_cards_player_skips_and_never_a_card_for_both(self):
        with self.assertRaisesMessage(ActionInvalid, "Only the player whose card it is can skip it."):
            act(dealt("t1", "q1", turn=1), 2, "skip")
        with self.assertRaisesMessage(ActionInvalid, "Only the player whose card it is can skip it."):
            act(dealt("q1", "t1"), 1, "skip")

    def test_no_skip_for_the_last_card_an_answered_truth_or_a_confirmed_dare(self):
        with self.assertRaisesMessage(ActionInvalid, "That was the last card."):
            act(dealt("t1", turn=1), 1, "skip")
        answered = act(dealt("t1", "q1", turn=1), 1, "respond", card="t1", aloud=True)
        with self.assertRaisesMessage(ActionInvalid, "You've already answered this one."):
            act(answered, 1, "skip")
        state = act(act(dealt("d1", "q1", turn=1), 1, "done", card="d1"), 2, "confirm", card="d1", verdict="yes")
        with self.assertRaisesMessage(ActionInvalid, "It's done: your partner confirmed it."):
            act(state, 1, "skip")

    def test_finishing_and_reset(self):
        state = act(dealt("q1"), 1, "next")
        self.assertTrue(view(state, 1)["finished"])
        state = act(state, 1, "reset")
        self.assertFalse(state["finished"])
        self.assertEqual(sorted(state["deck"]), sorted(BY_KEY))


class ForgetAndRefitTests(TestCase):
    def test_forgetting_clears_the_card_and_an_untouched_game_stays_the_same(self):
        untouched = dealt("q1", "t1")
        self.assertEqual(GAME.forget_answers(untouched), untouched)
        state = act(untouched, 1, "answer", card="q1", text="Private")
        self.assertNotIn("Private", str(GAME.forget_answers(state)))
        truth = act(dealt("t1", "q1", turn=1), 1, "respond", card="t1", text="Said")
        self.assertNotIn("Said", str(GAME.forget_answers(truth)))
        self.assertTrue(view(GAME.forget_answers(truth), 1)["drawn_by_you"])  # Still theirs.

    def test_a_turn_card_replaced_by_a_comfort_change_gives_the_turn_back(self):
        state = act(dealt("t1", "d1", "q1", turn=1), 1, "respond", card="t1", text="Gone")
        allowed = [card for card in CARDS if card["key"] != "t1"]
        refitted = GAME.refit(state, allowed, seed=1)
        self.assertEqual(refitted["current"]["key"], "d1")
        self.assertTrue(view(refitted, 1)["drawn_by_you"])
        self.assertNotIn("Gone", str(refitted))

    def test_a_new_card_after_the_last_one_is_dealt_properly(self):
        state = act(dealt("q1"), 1, "next")
        state = GAME.insert_card(state, BY_KEY["d1"], seed=3)
        self.assertEqual(state["current"]["key"], "d1")
        self.assertFalse(view(state, 1)["for_both"])


class MixedRoomsMigrationTests(TransactionTestCase):
    serialized_rollback = True  # Restore the question bank for later tests.
    BEFORE = [("play", "0003_answer_history"), ("game", "0013_mixed_card_types")]
    AFTER = [("play", "0004_mixed_turns")]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
        super().tearDown()

    def test_existing_mixed_rooms_keep_their_progress_and_undoing_restores_them(self):
        old = self.migrate(self.BEFORE)
        Room = old.get_model("play", "GameRoom")
        couple = old.get_model("couples", "Couple").objects.create()
        # The questions as they were then (later migrations add fields).
        questions = old.get_model("game", "Question").objects
        truth = questions.filter(mode="mixed", kind="truth").first()
        plain = questions.filter(mode="mixed", kind="").first()
        # As the shared deck stored them, before Mixed cards had kinds.
        old_card = {"key": f"q:{truth.pk}", "text": truth.text, "mode": "mixed", "kind": "", "custom": False}
        shared = {"deck": [f"q:{plain.pk}", f"q:{truth.pk}", "q:999999"], "position": 1, "seed": 5,
                  "finished": False, "current": old_card}
        room = Room.objects.create(couple=couple, game="questions", variant="mixed", state=shared)
        other = Room.objects.create(couple=couple, game="questions", variant="questions", state={"deck": []})

        self.migrate(self.AFTER)
        moved = GameRoom.objects.get(pk=room.pk)
        self.assertEqual(moved.game, "mixed_turns")
        self.assertEqual((moved.state["deck"], moved.state["position"]), (shared["deck"], 1))
        self.assertEqual(moved.state["current"]["kind"], "truth")
        self.assertEqual(moved.state["drawn_by"], moved.state["first_turn"])
        self.assertEqual(moved.state["turn"], 3 - moved.state["first_turn"])
        self.assertEqual(GameRoom.objects.get(pk=other.pk).game, "questions")  # Other modes untouched.

        self.migrate(self.BEFORE)
        back = Room.objects.get(pk=room.pk)
        self.assertEqual((back.game, sorted(back.state)), ("questions", sorted(shared)))

    def test_a_failure_part_way_changes_nothing(self):
        """One transaction: if moving any room fails, no room has moved and
        the migration isn't recorded, so the deploy stops and the old
        version stays live."""
        old = self.migrate(self.BEFORE)
        couples_ = old.get_model("couples", "Couple").objects
        plain = old.get_model("game", "Question").objects.filter(mode="mixed", kind="").first()
        card = {"key": f"q:{plain.pk}", "text": plain.text, "mode": "mixed", "kind": "", "custom": False}
        state = {"deck": [card["key"]], "position": 0, "seed": 1, "finished": False, "current": card}
        rooms = [old.get_model("play", "GameRoom").objects.create(
            couple=couples_.create(), game="questions", variant="mixed", state=state) for _ in range(2)]
        migration = importlib.import_module("play.migrations.0004_mixed_turns")
        real, calls = migration._fresh_card, []

        def fail_second(apps, current):
            calls.append(current)
            if len(calls) == 2:
                raise RuntimeError("Simulated failure")
            return real(apps, current)

        with mock.patch.object(migration, "_fresh_card", fail_second), self.assertRaises(RuntimeError):
            self.migrate(self.AFTER)
        self.assertEqual(len(calls), 2)  # The first room had been moved before the failure...
        for room in rooms:  # ...and is back as it was.
            stored = old.get_model("play", "GameRoom").objects.get(pk=room.pk)
            self.assertEqual((stored.game, stored.state), ("questions", state))
        applied = MigrationExecutor(connection).loader.applied_migrations
        self.assertNotIn(("play", "0004_mixed_turns"), applied)

    def test_a_question_on_screen_starts_with_no_answers(self):
        old = self.migrate(self.BEFORE)
        couple = old.get_model("couples", "Couple").objects.create()
        plain = old.get_model("game", "Question").objects.filter(mode="mixed", kind="").first()
        card = {"key": f"q:{plain.pk}", "text": plain.text, "mode": "mixed", "kind": "", "custom": False}
        room = old.get_model("play", "GameRoom").objects.create(
            couple=couple, game="questions", variant="mixed",
            state={"deck": [card["key"]], "position": 0, "seed": 1, "finished": False, "current": card})
        self.migrate(self.AFTER)
        state = GameRoom.objects.get(pk=room.pk).state
        self.assertEqual((state["phase"], state["answers"], state["drawn_by"]), ("answering", {}, None))


class RoomTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        for user in (self.ann, self.ben):
            record_consents(user, CONSENT_KINDS)
        patcher = mock.patch("play.modes.notify")
        patcher.start()
        self.addCleanup(patcher.stop)
        modes.start(self.ann, self.couple, "mixed")
        self.room = services.room_for(self.ann, self.couple, "mixed_turns", "mixed")

    def act(self, user, action, **payload):
        self.room.refresh_from_db()
        with mock.patch("notifications.push.notify_user"), self.captureOnCommitCallbacks(execute=True):
            services.apply_action(user, self.room.pk, action, self.room.version, str(uuid.uuid4()), payload)
        self.room.refresh_from_db()

    def show(self, question, turn=1):
        """Put a bank card on screen."""
        from play.cards import card_for_question
        state = dict(self.room.state, current=card_for_question(question), turn=turn, drawn_by=None)
        GameRoom.objects.filter(pk=self.room.pk).update(state=MixedGame._enter(GAME, state))
        self.room.refresh_from_db()
        return self.room.state["current"]["key"]

    def notes(self, user):
        return sorted(Notification.objects.filter(user=user, read_at__isnull=True).values_list("kind", flat=True))

    def test_the_deck_holds_every_modes_cards(self):
        from play.cards import DatabaseCards
        cards = DatabaseCards(self.couple, "mixed").all()
        self.assertEqual(sorted(self.room.state["deck"]), sorted(card["key"] for card in cards))
        self.assertEqual({card["mode"] for card in cards}, {value for value, _ in Question.MODES})

    def test_a_shared_deck_room_for_mixed_is_refused(self):
        with self.assertRaises(services.Invalid):
            services.room_for(self.ann, self.couple, "questions", "mixed")

    def test_answers_truths_and_dares_notify_without_text_and_go_on_next(self):
        card = self.show(Question.objects.filter(mode="mixed", kind="").first())
        self.act(self.ann, "answer", card=card, text="Hidden words")
        self.assertEqual(self.notes(self.ben), [notifications.ANSWERED])
        card = self.show(Question.objects.filter(mode="mixed", kind="truth").first(), turn=1)
        self.act(self.ann, "respond", card=card, text="Truth words")
        self.assertIn(notifications.TRUTH_ANSWERED, self.notes(self.ben))
        card = self.show(Question.objects.filter(mode="mixed", kind="dare").first(), turn=2)
        self.act(self.ben, "done", card=card)
        self.assertEqual(self.notes(self.ann), [notifications.DONE_CLAIMED])
        self.act(self.ann, "next")
        self.assertEqual(self.notes(self.ann) + self.notes(self.ben), [])
        payloads = str(list(RoomEvent.objects.filter(room=self.room).values_list("payload", flat=True)))
        self.assertNotIn("Hidden words", payloads)
        self.assertNotIn("Truth words", payloads)

    def test_the_play_page_plays_mixed_turns(self):
        client = Client()
        client.force_login(self.ann)
        html = client.get(f"/s/{self.couple.pk}/play/?mode=mixed").content.decode()
        for part in ('data-game="mixed_turns"', 'id="answer-panel"', 'id="pick-panel"', 'id="truth-panel"',
                     'id="done-panel"'):
            self.assertIn(part, html)
