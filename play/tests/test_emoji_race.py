"""Emoji Decoder, checkpoint 2: the rules on the server (owner, 2026-11-28).

Both race on the same puzzle; the first correct guess scores (easy 2,
medium 3, hard 4; a hint costs 1 in round 1 and 2 after, a correct answer
always scores at least 1). 3 tries each; "Give up" for each; the answer
shows only when someone solves it or both are out. Rounds of 10: round 1
5 easy, 4 medium, 1 hard; each rematch 5 medium, 5 hard; Reset goes back
to round 1; no repeats until the bank runs out. The answer never reaches
a player early, a hint only the one who asked, guesses only their writer,
and no notification is sent."""

import json
import threading
import uuid
from collections import Counter
from unittest import mock, skipUnless

from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase

from chat.tests import make_couple
from couples import services as couples
from couples.models import FRIENDS, Membership
from game import emoji
from game.models import EmojiPuzzle
from notifications.models import Notification
from play import modes, services
from play.cards import EmojiCards
from play.games import ActionInvalid
from play.games.emoji_race import EmojiRaceGame, pick_round
from play.models import RoomEvent

GAME = EmojiRaceGame()


def bank(easy=6, medium=6, hard=6):
    cards = []
    for difficulty, count in ((emoji.EASY, easy), (emoji.MEDIUM, medium), (emoji.HARD, hard)):
        for n in range(count):
            cards.append({"key": f"e:{difficulty}{n}", "emoji": f"{difficulty[0]}{n}", "answer": f"The {difficulty} {n}",
                          "alternatives": [f"{difficulty}{n}"], "hint": f"hint {difficulty} {n}",
                          "difficulty": difficulty, "category": "Test"})
    return cards


def difficulties(state, cards):
    by_key = {card["key"]: card["difficulty"] for card in cards}
    return [by_key[key] for key in state["puzzles"]]


class RoundTests(SimpleTestCase):
    def test_round_one_is_five_easy_four_medium_one_hard_easiest_first(self):
        cards = bank()
        state = GAME.start(cards, seed=1)
        self.assertEqual(difficulties(state, cards), ["easy"] * 5 + ["medium"] * 4 + ["hard"])
        self.assertEqual((state["round"], state["phase"], state["index"]), (1, "guessing", 0))

    def test_every_rematch_is_five_medium_five_hard_and_reset_goes_back_to_round_one(self):
        cards = bank(easy=20, medium=20, hard=20)
        state = dict(GAME.start(cards, seed=1), phase="finished")
        second = GAME.apply(state, "rematch", 1, cards, seed=2)
        self.assertEqual((second["round"], difficulties(second, cards)), (2, ["medium"] * 5 + ["hard"] * 5))
        third = GAME.apply(dict(second, phase="finished"), "rematch", 1, cards, seed=3)
        self.assertEqual((third["round"], Counter(difficulties(third, cards))), (3, {"medium": 5, "hard": 5}))
        back = GAME.apply(third, "reset", 1, cards, seed=4)
        self.assertEqual((back["round"], difficulties(back, cards)), (1, ["easy"] * 5 + ["medium"] * 4 + ["hard"]))

    def test_a_rematch_waits_for_the_end_of_the_round(self):
        with self.assertRaises(ActionInvalid):
            GAME.apply(GAME.start(bank(), seed=1), "rematch", 1, bank())

    def test_no_repeats_until_the_bank_runs_out_then_it_starts_over(self):
        cards = bank(easy=10, medium=8, hard=2)
        first, used = pick_round(cards, 1, [], __import__("random").Random(1))
        second, used = pick_round(cards, 1, used, __import__("random").Random(2))
        self.assertFalse(set(first) & set(second))  # 20 puzzles: two rounds without a repeat.
        third, _ = pick_round(cards, 1, used, __import__("random").Random(3))
        self.assertEqual(len(third), 10)  # The bank ran out: it starts over.

    def test_a_short_difficulty_is_filled_from_the_nearest(self):
        cards = bank(easy=2, medium=10, hard=10)
        state = GAME.start(cards, seed=1)
        self.assertEqual(Counter(difficulties(state, cards)), {"easy": 2, "medium": 7, "hard": 1})
        hard_short = bank(easy=10, medium=10, hard=1)
        later, _ = pick_round(hard_short, 2, [], __import__("random").Random(1))
        self.assertEqual(Counter(c["difficulty"] for c in hard_short if c["key"] in later), {"medium": 9, "hard": 1})


class GuessTests(SimpleTestCase):
    def setUp(self):
        self.cards = bank()
        self.state = GAME.start(self.cards, seed=1)
        self.key = self.state["current"]["key"]
        self.card = next(card for card in self.cards if card["key"] == self.key)

    def act(self, state, slot, action, **payload):
        return GAME.apply(state, action, slot, self.cards, payload={"card": self.key, **payload})

    def test_the_first_correct_guess_wins_the_points(self):
        state = self.act(self.state, 1, "guess", text="the EASY " + self.card["answer"].split()[-1] + "!")
        self.assertEqual(state["phase"], "over")
        self.assertEqual((state["outcome"]["winner"], state["outcome"]["points"]), ("1", 2))
        self.assertEqual(state["scores"], {"1": 2, "2": 0})
        with self.assertRaises(ActionInvalid):  # Too late for the other player.
            self.act(state, 2, "guess", text=self.card["answer"])

    def test_an_alternative_answer_counts(self):
        state = self.act(self.state, 2, "guess", text=self.card["alternatives"][0].upper())
        self.assertEqual(state["outcome"]["winner"], "2")

    def test_three_tries_each_then_the_answer_shows_for_nobody(self):
        state = self.state
        for _ in range(3):
            state = self.act(state, 1, "guess", text="nope")
        self.assertEqual(state["phase"], "guessing")  # The other player keeps going.
        with self.assertRaises(ActionInvalid):
            self.act(state, 1, "guess", text="once more")
        for _ in range(3):
            state = self.act(state, 2, "guess", text="no idea")
        self.assertEqual((state["phase"], state["outcome"]["winner"], state["outcome"]["points"]), ("over", None, 0))
        self.assertEqual(state["outcome"]["answer"], self.card["answer"])

    def test_give_up_needs_both_and_scores_nothing(self):
        state = self.act(self.state, 1, "give_up")
        self.assertEqual(state["phase"], "guessing")
        self.assertIsNone(GAME.view(state, 1)["outcome"])
        state = self.act(state, 2, "give_up")
        self.assertEqual((state["phase"], state["outcome"]["winner"]), ("over", None))
        self.assertEqual(state["scores"], {"1": 0, "2": 0})

    def test_giving_up_after_the_other_is_out_of_tries_ends_it(self):
        state = self.state
        for _ in range(3):
            state = self.act(state, 2, "guess", text="wrong")
        state = self.act(state, 1, "give_up")
        self.assertEqual(state["phase"], "over")

    def test_a_hint_costs_one_in_round_one_and_two_later_but_never_below_one(self):
        state = self.act(self.act(self.state, 1, "hint"), 1, "guess", text=self.card["answer"])
        self.assertEqual(state["outcome"]["points"], 1)  # Easy 2 - 1.
        later_cards = bank(easy=0, medium=10, hard=10)
        later = GAME.start(later_cards, seed=1, round_number=2)
        hard = next(c for c in later_cards if c["key"] == later["puzzles"][-1])
        later = dict(later, index=9, current={"key": hard["key"], "emoji": hard["emoji"], "category": "Test",
                                               "difficulty": "hard"})
        hinted = GAME.apply(later, "hint", 2, later_cards, payload={"card": hard["key"]})
        solved = GAME.apply(hinted, "guess", 2, later_cards, payload={"card": hard["key"], "text": hard["answer"]})
        self.assertEqual(solved["outcome"]["points"], 2)  # Hard 4 - 2.
        medium = next(c for c in later_cards if c["key"] == later["puzzles"][0])
        first = dict(later, index=0, current={"key": medium["key"], "emoji": medium["emoji"], "category": "Test",
                                               "difficulty": "medium"})
        first = GAME.apply(first, "hint", 1, later_cards, payload={"card": medium["key"]})
        self.assertEqual(GAME.apply(first, "guess", 1, later_cards,
                                    payload={"card": medium["key"], "text": medium["answer"]})["outcome"]["points"], 1)

    def test_a_guess_for_another_puzzle_is_refused(self):
        with self.assertRaises(ActionInvalid):
            GAME.apply(self.state, "guess", 1, self.cards, payload={"card": "e:hard0", "text": "x"})

    def test_bad_guesses_are_refused_and_cost_nothing(self):
        for text in ["", "   ", "x" * 101, None, 5]:
            with self.subTest(text=text), self.assertRaises(ActionInvalid):
                self.act(self.state, 1, "guess", text=text)
        self.assertEqual(self.state["players"]["1"]["tries"], 0)

    def test_next_then_the_end_of_the_round(self):
        with self.assertRaises(ActionInvalid):  # Not while it's still being guessed.
            GAME.apply(self.act(self.state, 1, "give_up"), "next", 1, self.cards)
        state = self.state
        for index in range(10):
            key = state["current"]["key"]
            state = GAME.apply(state, "give_up", 1, self.cards, payload={"card": key})
            state = GAME.apply(state, "give_up", 2, self.cards, payload={"card": key})
            state = GAME.apply(state, "next", 2, self.cards)
        self.assertEqual(state["phase"], "finished")
        self.assertEqual(len(GAME.view(state, 1)["results"]), 10)


class SecretTests(SimpleTestCase):
    """The answer, the hint and guesses, in what each player is sent."""

    def setUp(self):
        self.cards = bank()
        self.state = GAME.start(self.cards, seed=1)
        self.key = self.state["current"]["key"]
        self.card = next(card for card in self.cards if card["key"] == self.key)

    def sent(self, state, slot):
        return json.dumps(GAME.view(state, slot)).casefold()

    def test_the_answer_is_never_sent_before_the_puzzle_is_over(self):
        state = GAME.apply(self.state, "hint", 1, self.cards, payload={"card": self.key})
        state = GAME.apply(state, "guess", 2, self.cards, payload={"card": self.key, "text": "wrong"})
        state = GAME.apply(state, "give_up", 1, self.cards, payload={"card": self.key})
        for slot in (1, 2):
            sent = self.sent(state, slot)
            self.assertNotIn(self.card["answer"].casefold(), sent)
            for alternative in self.card["alternatives"]:
                self.assertNotIn(f'"{alternative.casefold()}"', sent)
        self.assertNotIn("answer", json.dumps(self.state["current"]))  # Not even stored with the puzzle.
        over = GAME.apply(state, "give_up", 2, self.cards, payload={"card": self.key})
        self.assertIn(self.card["answer"].casefold(), self.sent(over, 1))

    def test_a_hint_reaches_only_the_player_who_asked(self):
        state = GAME.apply(self.state, "hint", 1, self.cards, payload={"card": self.key})
        self.assertEqual(GAME.view(state, 1)["hint"], self.card["hint"])
        self.assertIsNone(GAME.view(state, 2)["hint"])
        self.assertNotIn(self.card["hint"].casefold(), self.sent(state, 2))

    def test_guesses_reach_only_their_writer(self):
        state = GAME.apply(self.state, "guess", 1, self.cards, payload={"card": self.key, "text": "my secret try"})
        self.assertEqual(GAME.view(state, 1)["my_guesses"], ["my secret try"])
        self.assertNotIn("my secret try", self.sent(state, 2))
        self.assertEqual(GAME.view(state, 2)["partner_tries_left"], 2)

    def test_guesses_go_when_the_puzzle_moves_on_or_the_game_is_left(self):
        state = GAME.apply(self.state, "guess", 1, self.cards, payload={"card": self.key, "text": "first try"})
        self.assertEqual(GAME.forget_answers(state)["players"]["1"]["guesses"], [])
        state = GAME.apply(state, "give_up", 1, self.cards, payload={"card": self.key})
        state = GAME.apply(state, "give_up", 2, self.cards, payload={"card": self.key})
        self.assertNotIn("first try", json.dumps(GAME.apply(state, "next", 1, self.cards)))


@mock.patch("play.modes.notify")
class ServiceTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")

    def room(self):
        modes.start(self.ann, self.couple, "emoji")
        return services.room_for(self.ann, self.couple, "emoji_race", "emoji")

    def act(self, user, room, action, **payload):
        room.refresh_from_db()
        services.apply_action(user, room.pk, action, room.version, str(uuid.uuid4()),
                              {"card": room.state["current"]["key"], **payload} if action != "next" else None)
        room.refresh_from_db()
        return room

    def answer(self, room):
        return EmojiPuzzle.objects.get(pk=room.state["current"]["key"][2:]).answer

    def test_a_real_round_from_the_owners_bank(self, _):
        room = self.room()
        by_pk = {f"e:{p.pk}": p for p in EmojiPuzzle.objects.all()}
        self.assertEqual([by_pk[key].difficulty for key in room.state["puzzles"]],
                         ["easy"] * 5 + ["medium"] * 4 + ["hard"])
        room = self.act(self.ben, room, "guess", text=self.answer(room))
        self.assertEqual(services.snapshot(room, self.ben)["state"]["my_score"], 2)
        self.assertEqual(services.snapshot(room, self.ann)["state"]["partner_score"], 2)

    def test_no_notifications_and_no_guess_text_in_the_history(self, _):
        room = self.room()
        Notification.objects.all().delete()
        room = self.act(self.ann, room, "guess", text="a private wrong guess")
        room = self.act(self.ben, room, "guess", text=self.answer(room))
        self.assertFalse(Notification.objects.exists())
        self.assertNotIn("a private wrong guess", json.dumps(list(RoomEvent.objects.values("payload"))))

    def test_keep_it_sweet_and_friends_filters(self, _):
        self.assertEqual(len(EmojiCards(self.couple).all()), 122)
        Membership.objects.filter(user=self.ben).update(comfort="sweet")
        self.assertTrue(all(p.level == "sweet" for p in EmojiPuzzle.objects.filter(
            pk__in=[card["key"][2:] for card in EmojiCards(self.couple).all()])))
        self.assertEqual(len(EmojiCards(self.couple).all()), 121)
        friends = couples.create_space(self.ann, FRIENDS)
        keys = [card["key"][2:] for card in EmojiCards(friends).all()]
        self.assertEqual(len(keys), 110)
        self.assertFalse(EmojiPuzzle.objects.filter(pk__in=keys, audience="couple_only").exists())
        couple_only = EmojiPuzzle.objects.filter(audience="couple_only").first()
        self.assertIsNone(EmojiCards(friends).get(f"e:{couple_only.pk}"))

    def test_turning_keep_it_sweet_on_replaces_spicy_puzzles_in_an_open_round(self, _):
        from play import comfort

        spicy = EmojiPuzzle.objects.get(level="spicy")
        room = self.room()
        state = dict(room.state, puzzles=[*room.state["puzzles"][:5], f"e:{spicy.pk}", *room.state["puzzles"][6:]],
                     difficulties=dict(room.state["difficulties"], **{f"e:{spicy.pk}": spicy.difficulty}))
        room.state = state
        room.save()
        comfort.set_level(self.ann, self.couple, "sweet")
        room.refresh_from_db()
        self.assertNotIn(f"e:{spicy.pk}", room.state["puzzles"])
        self.assertEqual(len(room.state["puzzles"]), 10)


@skipUnless(connection.vendor == "postgresql", "Real concurrency needs PostgreSQL.")
class RaceTests(TransactionTestCase):
    """Both send the right answer at the same moment: exactly one scores."""

    serialized_rollback = True

    def test_two_correct_guesses_at_once_score_once(self):
        couple, (ann, ben) = make_couple("ann@example.com", "ben@example.com")
        with mock.patch("play.modes.notify"):
            modes.start(ann, couple, "emoji")
        room = services.room_for(ann, couple, "emoji_race", "emoji")
        for attempt in range(5):
            room.refresh_from_db()
            key = room.state["current"]["key"]
            answer = EmojiPuzzle.objects.get(pk=key[2:]).answer
            version = room.version
            barrier, results = threading.Barrier(2), []

            def guess(user):
                try:
                    barrier.wait()
                    services.apply_action(user, room.pk, "guess", version, str(uuid.uuid4()),
                                          {"card": key, "text": answer})
                    results.append("ok")
                except services.PlayError as error:
                    results.append(type(error).__name__)
                finally:
                    connection.close()

            threads = [threading.Thread(target=guess, args=(user,)) for user in (ann, ben)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            room.refresh_from_db()
            with self.subTest(attempt=attempt):
                self.assertEqual(sorted(results), ["Stale", "ok"])
                self.assertEqual(sum(room.state["scores"].values()), 2 * (attempt + 1))  # Five easy ones first.
            services.apply_action(ann, room.pk, "next", room.version, str(uuid.uuid4()))
