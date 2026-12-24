"""Same Wavelength and Two Truths and a Lie: games played at each player's
own pace, together or apart."""

import json
import uuid

from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase

from chat.tests import make_couple
from couples.models import Couple
from game import wavelength as bank
from notifications.models import Notification
from play import modes, services
from play.games import ActionInvalid, get_game
from play.games.wavelength import CLOSE, MATCH, MISS, compare
from play.models import RoomEvent, StyleRecord


class CompareTests(SimpleTestCase):
    def test_what_counts_as_the_same(self):
        groups = [["puff puff", "puff-puff"], ["bus", "danfo"]]
        for a, b, verdict in [
            ("Suya", " suya! ", MATCH), ("the beach", "Beach", MATCH), ("Egg", "eggs", MATCH), ("danfo", "Bus", MATCH),
            ("pepper soup", "goat pepper soup", CLOSE), ("amalla", "amala", CLOSE), ("rice", "yam", MISS),
            ("no", "nothing", MISS), ("", "suya", MISS), ("cat", "car", MISS), ("car", "scarf", MISS), ("fly", "butterfly", MISS),
        ]:
            with self.subTest(a=a, b=b):
                self.assertEqual(compare(a, b, groups), verdict)
                self.assertEqual(compare(b, a, groups), verdict)

    def test_the_prompt_file_has_no_mistakes(self):
        self.assertEqual(bank.problems(), [])
        self.assertGreaterEqual(len(bank.for_couple(friends=False)), 60)
        self.assertGreaterEqual(len(bank.for_couple(friends=True)), 60)


class WavelengthTests(SimpleTestCase):
    def setUp(self):
        self.game = get_game("wavelength")
        self.cards = [{"key": f"p:{n}", "text": f"Prompt {n}", "groups": []} for n in range(12)]
        self.state = self.act(self.game.start(self.cards, 1), 1, "start")

    def act(self, state, slot, action, **payload):
        return self.game.apply(state, action, actor_slot=slot, cards=self.cards, payload=payload, seed=3)

    def answer_all(self, state, slot, texts):
        for n, text in enumerate(texts):
            state = self.act(state, slot, "answer", prompt=n, text=text)
        return state

    def test_one_visit_each_and_nothing_shows_early(self):
        state = self.answer_all(self.state, 1, ["Rice"] * 10)
        self.assertEqual(self.game.view(state, 1)["screen"], "waiting")
        view = self.game.view(state, 2)
        self.assertEqual((view["screen"], view["partner_answered"]), ("answer", 10))
        self.assertNotIn("Rice", json.dumps(view))
        for n in range(10):
            state = self.act(state, 2, "answer", prompt=n, text="rice" if n < 7 else "Yam porridge")
            shown = self.game.view(state, 2)
            self.assertEqual((shown["screen"], shown["current"]["matched"]), ("reveal", n < 7))
            state = self.act(state, 2, "next", prompt=n)
        self.assertEqual((state["phase"], state["team"]), ("round_over", 7))
        self.assertEqual(self.game.view(state, 2)["screen"], "end")
        # The first player still steps through their own reveals, then the end.
        first = self.game.view(state, 1)
        self.assertEqual((first["screen"], first["score"], first["current"]["prompt"]), ("reveal", 0, 0))

    def test_the_first_player_can_look_through_a_finished_game(self):
        state = self.answer_all(self.state, 1, ["Rice"] * 10)
        for n in range(10):
            state = self.act(state, 2, "answer", prompt=n, text="rice")
            state = self.act(state, 2, "next", prompt=n)
        for n in range(10):
            state = self.act(state, 1, "next", prompt=n)
        self.assertEqual(self.game.view(state, 1)["screen"], "end")
        self.assertEqual(self.game.view(state, 1)["score"], 10)

    def test_a_close_one_needs_both(self):
        state = self.act(self.state, 1, "answer", prompt=0, text="pepper soup")
        state = self.act(state, 2, "answer", prompt=0, text="goat pepper soup")
        with self.assertRaises(ActionInvalid):
            self.act(state, 1, "next", prompt=0)
        yes = self.act(state, 1, "vote", prompt=0, count=True)
        self.assertEqual((yes["team"], self.game.view(yes, 1)["current"]["matched"]), (0, None))
        self.assertEqual(self.act(yes, 2, "vote", prompt=0, count=True)["team"], 1)
        self.assertEqual(self.act(yes, 2, "vote", prompt=0, count=False)["team"], 0)
        with self.assertRaises(ActionInvalid):
            self.act(yes, 1, "vote", prompt=0, count=True)
        # Taken back while the other hasn't said, so nobody waits for ever.
        self.assertIs(self.game.view(self.act(yes, 1, "vote", prompt=0, count=False), 1)["current"]["matched"], False)

    def test_playing_again_never_takes_a_reveal_away(self):
        state = self.answer_all(self.state, 1, ["Rice"] * 10)
        for n in range(10):
            state = self.act(state, 2, "answer", prompt=n, text="rice")
            state = self.act(state, 2, "next", prompt=n)
        state = self.act(state, 2, "new_game")
        self.assertEqual(self.game.view(state, 2)["screen"], "answer")
        for n in range(10):
            view = self.game.view(state, 1)
            self.assertEqual((view["screen"], view["last_game"], view["current"]["prompt"], view["score"]), ("reveal", True, n, n))
            state = self.act(state, 1, "next", prompt=n)
        end = self.game.view(state, 1)  # And how it ended, before the new one.
        self.assertEqual((end["screen"], end["last_game"], end["score"], len(end["results"])), ("end", True, 10, 10))
        state = self.act(state, 1, "next")
        self.assertEqual((self.game.view(state, 1)["screen"], state["last"]), ("answer", None))

    def test_bad_input_is_refused(self):
        for payload in ({"prompt": 0, "text": ""}, {"prompt": 0, "text": "x" * 61}, {"prompt": 0, "text": None},
                        {"prompt": 1, "text": "Rice"}, {"prompt": True, "text": "Rice"}, {"prompt": 99, "text": "Rice"}, {}):
            with self.subTest(payload), self.assertRaises(ActionInvalid):
                self.act(self.state, 1, "answer", **payload)

    def test_switching_away_forgets_what_was_typed(self):
        state = self.answer_all(self.state, 1, ["Secret"] * 3)
        self.assertNotIn("Secret", json.dumps(self.game.forget_answers(state)))

    def test_prompts_do_not_repeat_until_they_run_out(self):
        self.assertEqual(len(set(self.state["used"])), 10)
        again = self.game.apply(dict(self.state, phase="round_over"), "new_game", 1, self.cards, seed=9)
        self.assertEqual(len(again["prompts"]), 10)


class TwoTruthsTests(SimpleTestCase):
    LINES = ["I met Burna Boy", "I can't swim", "I failed my driving test"]

    def setUp(self):
        self.game = get_game("two_truths")
        self.state = self.act(self.game.start([], 1), 1, "start")

    def act(self, state, slot, action, **payload):
        return self.game.apply(state, action, actor_slot=slot, payload=payload, seed=3)

    def write(self, state, slot, number, lie=0):
        return self.act(state, slot, "write", round=number, lines=[f"{x} {slot}{number}" for x in self.LINES], lie=lie)

    def test_the_lie_never_shows_before_the_guess(self):
        state = self.write(self.state, 1, 0, lie=2)
        view = self.game.view(state, 2)
        self.assertEqual(view["screen"], "write")  # Their own first; the other's wait.
        state = self.write(state, 2, 0)
        view = self.game.view(state, 2)
        self.assertEqual((view["screen"], "lie" in view["current"]), ("guess", False))
        state = self.act(state, 2, "guess", round=0, pick=2)
        view = self.game.view(state, 2)
        self.assertEqual((view["screen"], view["current"]["lie"], view["my_score"]), ("reveal", 2, 1))

    def test_a_whole_game_with_all_three_written_first(self):
        state = self.state
        for number in range(3):
            state = self.write(state, 1, number, lie=1)
        self.assertEqual(self.game.view(state, 1)["screen"], "waiting")
        for number in range(3):
            state = self.write(state, 2, number, lie=0)
            state = self.act(state, 2, "guess", round=number, pick=1)
            state = self.act(state, 2, "next", round=number)
            self.assertNotEqual(state["phase"], "round_over")
        for number in range(3):
            state = self.act(state, 1, "guess", round=number, pick=2)
            state = self.act(state, 1, "next", round=number)
        self.assertEqual((state["phase"], state["totals"]), ("round_over", {"1": 0, "2": 3}))
        self.assertEqual(self.game.view(state, 2)["winner"], "you")
        self.assertEqual([r["caught"] for r in self.game.view(state, 1)["results"]], [True] * 3)
        self.assertEqual(self.game.badges_earned(state["results"]), {"sharp_eye", "poker_face"})

    def test_playing_again_never_takes_a_reveal_away(self):
        state = self.state
        for number in range(3):
            state = self.write(self.write(state, 1, number), 2, number)
            state = self.act(state, 1, "guess", round=number, pick=0)
            state = self.act(state, 1, "next", round=number)
            state = self.act(state, 2, "guess", round=number, pick=1)
        state = self.act(state, 2, "next", round=0)
        self.assertEqual(state["phase"], "round_over")
        state = self.act(state, 1, "new_game")
        self.assertEqual(self.game.view(state, 1)["screen"], "write")
        for number in (1, 2):
            view = self.game.view(state, 2)
            self.assertEqual((view["screen"], view["current"]["round"]), ("reveal", number))
            state = self.act(state, 2, "next", round=number)
        self.assertEqual((self.game.view(state, 2)["screen"], self.game.view(state, 2)["last_game"]), ("end", True))
        state = self.act(state, 2, "next")
        self.assertEqual((self.game.view(state, 2)["screen"], state["last"]), ("write", None))

    def test_whoever_finished_first_still_sees_the_end_after_play_again(self):
        state = self.state
        for number in range(3):
            state = self.write(self.write(state, 1, number), 2, number)
            state = self.act(state, 1, "guess", round=number, pick=0)
            state = self.act(state, 1, "next", round=number)
        self.assertEqual(self.game.view(state, 1)["screen"], "waiting")
        for number in range(3):
            state = self.act(state, 2, "guess", round=number, pick=1)
            if number == 2:  # The last guess ends it, without a Next.
                self.assertEqual((state["phase"], self.game.view(state, 1)["screen"]), ("round_over", "end"))
            state = self.act(state, 2, "next", round=number)
        state = self.act(state, 2, "new_game")
        self.assertEqual((self.game.view(state, 1)["screen"], len(self.game.view(state, 1)["results"])), ("end", 3))
        self.assertEqual(self.game.view(self.act(state, 1, "next"), 1)["screen"], "write")

    def test_hiding_a_line_hides_it_for_that_player_only(self):
        state = self.write(self.write(self.state, 1, 0), 2, 0)
        state = self.act(state, 2, "hide", round=0, line=1)
        self.assertEqual(self.game.view(state, 2)["current"]["lines"][1], "")
        self.assertTrue(self.game.view(state, 1)["current"]["lines"][1])

    def test_bad_input_is_refused(self):
        good = {"round": 0, "lines": self.LINES, "lie": 0}
        for change in ({"round": 1}, {"lines": self.LINES[:2]}, {"lines": ["a", "a", "b"]}, {"lines": ["", "b", "c"]},
                       {"lines": ["x" * 101, "b", "c"]}, {"lines": [1, 2, 3]}, {"lie": 3}, {"lie": True}, {"lie": None}):
            with self.subTest(change), self.assertRaises(ActionInvalid):
                self.act(self.state, 1, "write", **{**good, **change})


class RoomTests(TestCase):
    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")

    def open(self, mode):
        self.room = services.room_for(self.ann, self.couple, modes.MODE_GAMES[mode], mode)

    def act(self, user, action, **payload):
        self.room = services.apply_action(user, self.room.pk, action, self.room.version, str(uuid.uuid4()), payload)
        return self.room.state

    def unread(self, user):
        return sorted(Notification.objects.filter(user=user, read_at__isnull=True).values_list("kind", flat=True))

    def test_a_game_of_wavelength_apart(self):
        self.open("wave")
        self.act(self.ann, "start")
        for n in range(10):
            self.assertEqual(self.unread(self.ben), [])
            self.act(self.ann, "answer", prompt=n, text="Suya")
        self.assertEqual(self.unread(self.ben), ["your_turn"])
        self.act(self.ben, "answer", prompt=0, text="suya")
        self.assertEqual((self.unread(self.ann), self.unread(self.ben)), (["answers_revealed"], []))
        self.act(self.ben, "next", prompt=0)
        for n in range(1, 10):
            self.act(self.ben, "answer", prompt=n, text="suya")
            self.act(self.ben, "next", prompt=n)
        record = StyleRecord.objects.get(game="wavelength")
        self.assertEqual((record.best_round, record.solved, {b["key"] for b in record.badges}), (10, 10, {"all_ten", "seven_up"}))
        self.assertTrue(services.snapshot(self.room, self.ben)["state"]["new_best"])
        self.assertNotIn("uya", json.dumps(list(RoomEvent.objects.values_list("payload", flat=True))))

    def test_two_truths_records_the_winner_and_keeps_the_history_empty(self):
        self.open("truths")
        self.act(self.ann, "start")
        for n in range(3):
            for user in (self.ann, self.ben):
                self.act(user, "write", round=n, lines=["Amala", "Boli", "Corn"], lie=1)
            self.act(self.ann, "guess", round=n, pick=1)
            self.act(self.ben, "guess", round=n, pick=0)
            for user in (self.ann, self.ben):
                self.act(user, "next", round=n)
        record = StyleRecord.objects.get(game="two_truths")
        self.assertEqual((record.race_wins_1, record.race_wins_2, record.solved), (1, 0, 3))
        self.assertNotIn("Amala", json.dumps(list(RoomEvent.objects.values_list("payload", flat=True))))

    def test_the_page_opens_for_couples_and_friends(self):
        for kind in ("couple", "friends"):
            Couple.objects.filter(pk=self.couple.pk).update(kind=kind)
            for mode, name in (("wave", "Same Wavelength"), ("truths", "Two Truths and a Lie")):
                self.couple = Couple.objects.get(pk=self.couple.pk)
                client = Client()
                client.force_login(self.ann)
                page = client.get(f"/s/{self.couple.pk}/play/?mode={mode}")
                self.assertContains(page, "own-pace.js")
                self.assertContains(page, name)
                self.assertContains(client.get(f"/s/{self.couple.pk}/modes/"), f'data-mode="{mode}"')
                self.assertContains(client.get(f"/s/{self.couple.pk}/"), name)

    def test_a_friends_space_never_gets_couple_prompts(self):
        from play.cards import cards_for

        Couple.objects.filter(pk=self.couple.pk).update(kind="friends")
        couple = Couple.objects.get(pk=self.couple.pk)
        keys = {card["key"] for card in cards_for(couple, "wave").all()}
        romantic = {f"p:{row['ref']}" for row in bank.prompts() if row["audience"] == "couple_only"}
        self.assertFalse(keys & romantic)
        self.assertGreaterEqual(len(keys), 60)
