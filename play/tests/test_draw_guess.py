"""Draw & Guess (play.games.draw_guess, game.drawing): the word stays secret
until the guessing is over, a drawing is only pen strokes, and nobody loses
a drawing they haven't seen."""

import json
import uuid

from channels.testing import WebsocketCommunicator
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, override_settings

from chat.tests import make_couple
from couples.models import Couple
from game import drawing as bank
from game.emoji import normalise
from notifications.models import Notification
from play import modes, services
from play.cards import cards_for
from play.games import ActionInvalid, get_game
from play.games import draw_guess as dg
from play.models import GameRoom, RoomEvent, StyleRecord

STROKES = [{"c": 0, "w": 0, "p": "10102020"}, {"c": 1, "w": 1, "p": "30ff"}]


class WordTests(SimpleTestCase):
    def test_the_file_is_clean_and_big_enough(self):
        self.assertEqual(bank.problems(), [])
        for friends in (True, False):
            cards = bank.for_couple(friends)
            for level in bank.DIFFICULTIES:
                self.assertGreaterEqual(sum(1 for card in cards if card["difficulty"] == level), 60)

    def test_friends_never_get_couple_words(self):
        romantic = {row["word"] for row in bank.words() if row["audience"] == "couple_only"}
        self.assertIn("First date", romantic)
        self.assertFalse(romantic & {card["text"] for card in bank.for_couple(True)})


class GameTests(SimpleTestCase):
    def setUp(self):
        self.game = get_game("draw_guess")
        self.cards = bank.for_couple(False)
        self.state = self.act(self.game.start(self.cards, 1), 1, "start")

    def act(self, state, slot, action, **payload):
        return self.game.apply(state, action, actor_slot=slot, cards=self.cards, payload=payload, seed=7)

    def view(self, state, slot):
        return self.game.view(state, slot)

    def sketch(self, state, slot, number=0, pick=0):
        return self.act(state, slot, "sketch", round=number, word=state["offers"][str(slot)][number][pick]["key"], strokes=STROKES)

    def word(self, state, slot, number=0):
        return state["drawings"][str(3 - slot)][number]["word"]["text"]

    def test_three_words_to_pick_from_one_of_each_difficulty_never_repeated(self):
        level = {card["key"]: card["difficulty"] for card in self.cards}
        offers = [offer for slot in "12" for offer in self.state["offers"][slot]]
        for offer in offers:
            self.assertEqual({level[word["key"]] for word in offer}, set(bank.DIFFICULTIES))
        self.assertEqual(len({word["key"] for offer in offers for word in offer}), 18)
        again = self.game._game(self.state, get_source(self.cards), 3)
        self.assertFalse({w["key"] for o in again["offers"]["1"] for w in o} & {w["key"] for o in offers for w in o})

    def test_the_words_start_again_once_all_are_used(self):
        state = self.state
        for seed in range(30):
            state = self.game._game(state, get_source(self.cards), seed)
            self.assertEqual([len(offer) for slot in "12" for offer in state["offers"][slot]], [3] * 6)

    def test_the_word_is_secret_until_the_guessing_is_over(self):
        state = self.sketch(self.sketch(self.state, 1), 2)
        view = self.view(state, 2)
        self.assertEqual((view["screen"], view["current"]["strokes"]), ("guess", STROKES))
        word = self.word(state, 2)
        self.assertNotIn(word, json.dumps(view))
        self.assertEqual(view["current"]["letters"], [len(part) for part in word.split()])
        for text in ("zzz one", "zzz two"):
            self.assertIsNone(self.view(state, 2)["current"]["first"])
            state = self.act(state, 2, "guess", round=0, text=text)
        self.assertEqual(self.view(state, 2)["current"]["first"], word[0].upper())
        self.assertNotIn("zzz", json.dumps(self.view(state, 1)))  # Until the end.
        state = self.act(state, 2, "guess", round=0, text=word.upper())
        self.assertEqual((self.view(state, 2)["screen"], self.view(state, 2)["current"]["word"]), ("reveal", word))
        self.assertEqual((state["team"], self.view(state, 2)["score"]), (1, 0))

    def test_other_names_count_and_one_letter_out_is_free(self):
        card = {"key": "d:x", "text": "Okada", "also": ["motorcycle"]}
        state = dict(self.state, offers={**self.state["offers"], "1": [[card], *self.state["offers"]["1"][1:]]})
        state = self.sketch(self.sketch(state, 1), 2)
        near = self.act(state, 2, "guess", round=0, text="okade")
        self.assertEqual((near["guesses"]["2"][0]["tries"][0]["close"], self.view(near, 2)["current"]["tries_left"]), (True, 6))
        with self.assertRaises(ActionInvalid):
            self.act(near, 2, "guess", round=0, text="Okade!")
        self.assertTrue(self.act(near, 2, "guess", round=0, text="a motor-cycle")["guesses"]["2"][0]["solved"])

    def test_six_tries_or_show_me_end_it_without_a_point(self):
        state = self.sketch(self.sketch(self.state, 1), 2)
        for n in range(6):
            state = self.act(state, 2, "guess", round=0, text=f"zzz {n}")
        self.assertEqual((self.view(state, 2)["screen"], state["team"]), ("reveal", 0))
        with self.assertRaises(ActionInvalid):
            self.act(state, 2, "guess", round=0, text="one more")
        shown = self.act(self.sketch(self.sketch(self.state, 1), 2), 2, "show", round=0)
        self.assertEqual((self.view(shown, 2)["current"]["solved"], shown["team"]), (False, 0))

    def finish(self):
        state = self.state
        for slot in (1, 2):
            for n in range(3):
                state = self.sketch(state, slot, n, pick=n)
        for slot in (2, 1):
            for n in range(3):
                state = self.act(state, slot, "guess", round=n, text=self.word(state, slot, n))
                if slot == 1:
                    state = self.act(state, slot, "next", round=n)
        return state

    def test_a_whole_game_drawn_ahead_and_the_end_for_whoever_was_last(self):
        state = self.finish()
        self.assertEqual((state["phase"], state["team"]), ("round_over", 6))
        end = self.view(state, 1)
        self.assertEqual((end["screen"], end["score"], end["stars"], len(end["results"])), ("end", 6, 3, 6))
        self.assertEqual(self.game.badges_earned(state["results"]), {"all_six", "first_try"})
        self.assertEqual(self.view(state, 2)["screen"], "reveal")
        state = self.act(state, 1, "new_game")  # Before the other has looked.
        self.assertEqual(self.view(state, 1)["screen"], "write")
        for n in range(3):
            view = self.view(state, 2)
            self.assertEqual((view["screen"], view["last_game"]), ("reveal", True))
            state = self.act(state, 2, "next", round=n)
        self.assertEqual((self.view(state, 2)["screen"], len(self.view(state, 2)["results"])), ("end", 6))
        state = self.act(state, 2, "next")
        self.assertEqual((self.view(state, 2)["screen"], state["last"]), ("write", None))

    def test_whoever_drew_it_watches_the_guesses_come_in(self):
        state = self.sketch(self.state, 1)
        self.assertIsNone(self.view(self.sketch(self.state, 1), 1).get("watching"))
        for n in range(3):
            state = self.sketch(state, 1, n) if n else state
        self.assertIsNone(self.view(state, 1).get("watching"))
        state = self.sketch(state, 2)
        state = self.act(state, 1, "guess", round=0, text=self.word(state, 1))
        state = self.act(state, 1, "next", round=0)
        self.assertEqual(self.view(state, 1)["screen"], "waiting")
        state = self.act(state, 2, "guess", round=0, text="a purple goat")
        seen = self.view(state, 1)["watching"]
        self.assertEqual(([t["text"] for t in seen["tried"]], seen["over"], seen["word"]), (["a purple goat"], False, self.word(state, 2)))
        state = self.act(state, 2, "guess", round=0, text=self.word(state, 2))
        self.assertTrue(self.view(state, 1)["watching"]["solved"])

    def test_a_written_clue_in_place_of_a_drawing(self):
        word = self.state["offers"]["1"][0][0]
        for bad in ("", "x" * 61, None, 3, f"it's a {word['text'].lower()}!"):
            with self.subTest(bad), self.assertRaises(ActionInvalid):
                self.act(self.state, 1, "sketch", round=0, word=word["key"], clue=bad)
        state = self.act(self.state, 1, "sketch", round=0, word=word["key"], clue="qqq zzz")
        seen = self.view(self.sketch(state, 2), 2)["current"]
        self.assertEqual((seen["clue"], seen["strokes"]), ("qqq zzz", []))
        self.assertNotIn("word", seen)

    def test_only_pen_strokes_are_taken(self):
        key = self.state["offers"]["1"][0][0]["key"]
        good = {"c": 0, "w": 0, "p": "1010"}
        for strokes in (None, [], "x", [1], [{**good, "c": 7}], [{**good, "c": True}], [{**good, "w": 3}], [{**good, "p": ""}], [{**good, "p": "10"}],
                        [{**good, "p": "1010\n"}], [{**good, "p": "GG00"}], [{**good, "p": "<svg"}], [good] * 301, [{**good, "p": "1010" * 2601}]):
            with self.subTest(str(strokes)[:40]), self.assertRaises(ActionInvalid):
                self.act(self.state, 1, "sketch", round=0, word=key, strokes=strokes)
        kept = self.act(self.state, 1, "sketch", round=0, word=key, strokes=[{**good, "note": "hello"}])
        self.assertEqual(kept["drawings"]["1"][0]["strokes"], [good])
        for wrong in ({"word": "d:nope"}, {"round": 1}):
            with self.assertRaises(ActionInvalid):
                self.act(self.state, 1, "sketch", **{"round": 0, "word": key, "strokes": [good], **wrong})

    def test_forgetting_leaves_only_the_score(self):
        gone = self.game.forget_answers(self.finish())
        self.assertNotIn("strokes", json.dumps(gone))
        self.assertEqual((gone["team"], self.view(gone, 1)["screen"], self.view(gone, 1)["results"]), (6, "end", []))
        self.assertEqual(self.game.forget_answers(self.sketch(self.state, 1))["phase"], "choosing")


def get_source(cards):
    from play.games import as_source

    return as_source(cards)


class RoomTests(TestCase):
    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.room = services.room_for(self.ann, self.couple, "draw_guess", "draw")

    def act(self, user, action, **payload):
        self.room = services.apply_action(user, self.room.pk, action, self.room.version, str(uuid.uuid4()), payload)
        return self.room.state

    def unread(self, user):
        return sorted(Notification.objects.filter(user=user, read_at__isnull=True).values_list("kind", flat=True))

    def test_a_game_apart_with_one_alert_each_way_and_nothing_in_the_history(self):
        state = self.act(self.ann, "start")
        for n in range(3):
            self.assertEqual(self.unread(self.ben), ["your_turn"] if n else [])
            state = self.act(self.ann, "sketch", round=n, word=state["offers"]["1"][n][0]["key"], strokes=STROKES)
        state = self.act(self.ben, "sketch", round=0, word=state["offers"]["2"][0][0]["key"], strokes=STROKES)
        self.assertEqual(self.unread(self.ann), ["answers_revealed"])
        self.act(self.ben, "guess", round=0, text="something else")
        history = json.dumps(list(RoomEvent.objects.values_list("payload", flat=True)))
        self.assertNotIn("10102020", history)
        self.assertNotIn("something else", history)

    def test_the_score_is_kept_for_the_space(self):
        state = self.act(self.ann, "start")
        for user, slot in ((self.ann, "1"), (self.ben, "2")):
            for n in range(3):
                state = self.act(user, "sketch", round=n, word=state["offers"][slot][n][0]["key"], strokes=STROKES)
        for user, other in ((self.ann, "2"), (self.ben, "1")):
            for n in range(3):
                self.act(user, "guess", round=n, text=state["drawings"][other][n]["word"]["text"])
                self.act(user, "next", round=n)
        record = StyleRecord.objects.get(game="draw_guess")
        self.assertEqual((record.best_round, record.solved), (6, 6))

    def test_the_page_the_menu_and_the_space_offer_it_to_couples_and_friends(self):
        for kind in ("couple", "friends"):
            Couple.objects.filter(pk=self.couple.pk).update(kind=kind)
            client = Client()
            client.force_login(self.ann)
            page = client.get(f"/s/{self.couple.pk}/play/?mode=draw")
            self.assertContains(page, "js/sketch.js")
            self.assertContains(page, "Draw &amp; Guess")
            self.assertContains(client.get(f"/s/{self.couple.pk}/modes/"), 'data-mode="draw"')
            self.assertTrue(cards_for(Couple.objects.get(pk=self.couple.pk), "draw").all())


@override_settings(CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}})
class SocketTests(TransactionTestCase):
    """A full drawing fits through the connection; other games keep the small limit."""

    def test_the_biggest_drawing_goes_through_and_only_here(self):
        from asgiref.sync import async_to_sync

        couple, (ann, _) = make_couple("ann@example.com", "ben@example.com")
        room = services.room_for(ann, couple, "draw_guess", "draw")
        room = services.apply_action(ann, room.pk, "start", room.version, str(uuid.uuid4()), {})
        full = [{"c": 0, "w": 0, "p": "1020" * 8} for _ in range(299)] + [{"c": 0, "w": 0, "p": "1020" * 208}]
        message = json.dumps({"type": "action", "action": "sketch", "expectedVersion": room.version, "requestId": str(uuid.uuid4()),
                              "payload": {"round": 0, "word": room.state["offers"]["1"][0][0]["key"], "strokes": full}})
        self.assertLess(len(message), 24_000)

        async def send(game, mode):
            from play.consumers import RoomConsumer

            wire = WebsocketCommunicator(RoomConsumer.as_asgi(), "/ws/")
            wire.scope.update(user=ann, url_route={"kwargs": {"space_id": couple.pk, "game": game, "variant": mode}})
            assert (await wire.connect())[0]
            await wire.receive_json_from()
            await wire.send_to(text_data=message)
            answer = await wire.receive_json_from(timeout=5)
            await wire.disconnect()
            return answer

        self.assertEqual(async_to_sync(send)("draw_guess", "draw")["state"]["written"], 1)
        self.assertEqual(async_to_sync(send)("ayo", "ayo")["detail"], "Message too large.")
        self.assertEqual(len(GameRoom.objects.get(pk=room.pk).state["drawings"]["1"][0]["strokes"]), dg.MAX_STROKES)
