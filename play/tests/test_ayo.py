"""Ayo (play.games.ayo): the seed game's rules, and a game played apart."""

import random
import uuid

from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase

from chat.tests import make_couple
from notifications.models import Notification
from play import modes, services
from play.games import ActionInvalid, get_game
from play.games.ayo import QUIET_MOVES, move, moves, sow
from play.models import StyleRecord


class RuleTests(SimpleTestCase):
    def test_sowing_goes_round_and_skips_the_pit_it_came_from(self):
        board, path = sow([4] * 12, 2)
        self.assertEqual((board, path), ([4, 4, 0, 5, 5, 5, 5, 4, 4, 4, 4, 4], [3, 4, 5, 6]))
        board, path = sow([13] + [0] * 11, 0)
        self.assertEqual((board[0], board[1], board[2], len(path)), (0, 2, 2, 13))

    def test_two_or_three_are_won_going_back(self):
        pits = [0, 0, 0, 0, 0, 3, 1, 2, 1, 4, 0, 0]
        board, gain, _, taken = move(pits, "1", 5)
        self.assertEqual((gain, taken, board[6:]), (7, [8, 7, 6], [0, 0, 0, 4, 0, 0]))
        self.assertEqual(move([0, 0, 0, 0, 2, 0, 3, 1, 0, 0, 0, 0], "1", 4)[1], 0)  # Four: nothing.
        self.assertEqual(move([1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1], "2", 11)[1], 2)  # Round the corner.

    def test_never_everything_they_have(self):
        board, gain, _, taken = move([0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0], "1", 5)
        self.assertEqual((gain, taken, board[6]), (0, [], 2))

    def test_the_other_player_is_left_a_seed_if_there_is_a_way(self):
        self.assertEqual(moves([1, 0, 0, 0, 0, 2, 0, 0, 0, 0, 0, 0], "1"), [5])
        self.assertEqual(moves([1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], "1"), [])

    def test_random_games_always_end_with_48_seeds(self):
        game = get_game("ayo")
        for seed in range(150):
            rng, state, played = random.Random(seed), game.apply(game.start([], 1), "start", 1, seed=seed), 0
            while state["phase"] == "playing":
                self.assertEqual(sum(state["pits"]) + sum(state["won"].values()), 48)
                view = game.view(state, int(state["turn"]))
                self.assertEqual((view["screen"], game.view(state, 3 - int(state["turn"]))["screen"]), ("play", "waiting"))
                state = game.apply(state, "sow", int(state["turn"]), payload={"pit": rng.choice(view["playable"])})
                played += 1
                self.assertLess(played, 40 * QUIET_MOVES)
            best = max(state["won"].values())
            self.assertTrue(best >= 25 or sum(state["won"].values()) == 48)
            self.assertEqual({game.view(state, 1)["screen"], game.view(state, 2)["screen"]}, {"end"})

    def test_only_your_turn_and_your_pits(self):
        game = get_game("ayo")
        state = game.apply(game.start([], 1), "start", 1, seed=1)
        me = int(state["turn"])
        with self.assertRaises(ActionInvalid):
            game.apply(state, "sow", 3 - me, payload={"pit": 0})
        for pit in (6, -1, None, True, "0"):
            with self.subTest(pit), self.assertRaises(ActionInvalid):
                game.apply(state, "sow", me, payload={"pit": pit})
        after = game.apply(state, "sow", me, payload={"pit": 0})
        mine, theirs = game.view(after, me), game.view(after, 3 - me)
        self.assertEqual((mine["pits"][:6], theirs["pits"][6:]), ([0, 5, 5, 5, 5, 4], [0, 5, 5, 5, 5, 4]))
        self.assertEqual((mine["last"]["by_you"], theirs["last"]["path"]), (True, [7, 8, 9, 10]))


class OwnPaceTests(TestCase):
    """The own-pace games are open beside the space's current mode."""

    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        modes.start(self.ann, self.couple, "questions")
        self.room = services.room_for(self.ann, self.couple, "ayo", "ayo")

    def act(self, user, action, **payload):
        self.room = services.apply_action(user, self.room.pk, action, self.room.version, str(uuid.uuid4()), payload)
        return self.room.state

    def test_a_whole_game_beside_questions_with_turn_alerts(self):
        self.act(self.ann, "start")
        first = {(n.user, n.kind) for n in Notification.objects.filter(read_at__isnull=True)}
        self.assertEqual(first, {(self.ben, "your_turn")} if self.room.state["turn"] == "2" else set())
        users = {"1": self.ann, "2": self.ben}
        rng, told = random.Random(4), 0
        while self.room.state["phase"] == "playing":
            slot = self.room.state["turn"]
            view = services.snapshot(self.room, users[slot])["state"]
            self.act(users[slot], "sow", pit=rng.choice(view["playable"]))
            unread = Notification.objects.filter(read_at__isnull=True)
            self.assertEqual({(n.user, n.kind, n.mode) for n in unread}, {(users["2" if slot == "1" else "1"], "your_turn" if self.room.state["phase"] == "playing" else "game_over", "ayo")})
            told += 1
        self.assertGreater(told, 10)
        record = StyleRecord.objects.get(game="ayo")
        self.assertEqual((record.solved, record.race_wins_1 + record.race_wins_2 + record.race_ties), (1, 1))
        self.assertEqual(modes.current_mode(self.ann, self.couple), "questions")

    def test_playing_again_still_shows_the_other_how_it_ended(self):
        self.act(self.ann, "start")
        self.act(self.ann, "give_up")
        end = services.snapshot(self.room, self.ben)["state"]
        self.assertEqual((end["screen"], end["winner"], end["my_score"]), ("end", "you", 48))
        self.act(self.ann, "new_game")
        self.assertNotEqual(services.snapshot(self.room, self.ann)["state"]["screen"], "end")
        self.assertTrue(services.snapshot(self.room, self.ben)["state"]["last_game"])
        self.act(self.ben, "next")
        self.assertIn(services.snapshot(self.room, self.ben)["state"]["screen"], ("play", "waiting"))

    def test_the_pages(self):
        client = Client()
        client.force_login(self.ann)
        for mode in modes.OWN_PACE:
            self.assertContains(client.get(f"/s/{self.couple.pk}/play/?mode={mode}"), f"/{mode}/")
        self.act(self.ann, "start")
        turn = self.room.state["turn"]
        client.force_login(self.ann if turn == "1" else self.ben)
        self.assertContains(client.get(f"/s/{self.couple.pk}/"), "Your turn")
        self.assertContains(client.get(f"/s/{self.couple.pk}/"), "It&#x27;s your turn")  # And it's the big one.

    def test_they_are_never_asked_for_as_a_switch(self):
        with self.assertRaises(modes.Invalid):
            modes.request_switch(self.ann, self.couple, "ayo", 1)
        with self.assertRaises(modes.Invalid):
            modes.start(self.ann, self.couple, "wave")
