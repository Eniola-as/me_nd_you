"""Emoji Decoder on the play-style layer (owner, 2026-11-28).

Both see the same puzzle, with the answer's word count and a timer (easy
45 s, medium 60 s, hard 75 s) kept by the server. Rounds of 10: round 1
5 easy, 4 medium, 1 hard; later rounds 5 medium, 5 hard; a game is 3
rounds; Reset goes back to the start screen and round 1. Easy 2, medium
3, hard 4; the last puzzle of a round is worth double; a hint costs 1 in
round 1 and 2 later; a correct answer scores at least 1.

Race: 3 tries each, the first correct gets full points and a second
correct half (rounded up); hints and guesses stay private. Team up: 5
tries between them, one award, one shared hint, and ending early needs
both to give up. "So close!" (one letter off an answer of 5+ letters)
costs no try, 3 times per player per puzzle. The answer is never sent
before the reveal, guesses never reach the history, and an expired
puzzle or reveal is settled on the next read or action; if nobody was
online, the next puzzle waits on "Ready?" until both are ready or one
starts without the other."""

import json
import threading
import uuid
from collections import Counter
from datetime import timedelta
from unittest import mock, skipUnless

from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone

from chat.tests import make_couple
from couples import services as couples
from couples.models import FRIENDS, Membership
from game import emoji
from game.models import EmojiPuzzle
from notifications.models import Notification
from play import modes, services
from play.cards import EmojiCards
from play.games import ActionInvalid
from play.games.emoji_decoder import EmojiDecoderGame, pick_round
from play.models import GameRoom, RoomEvent

GAME = EmojiDecoderGame()
T0 = 1_000_000_000  # Milliseconds; the server's clock in these tests.


def bank(easy=6, medium=6, hard=6):
    cards = []
    for difficulty, count in ((emoji.EASY, easy), (emoji.MEDIUM, medium), (emoji.HARD, hard)):
        for n in range(count):
            cards.append({"key": f"e:{difficulty}{n}", "emoji": f"{difficulty[0]}{n}",
                          "answer": f"The {difficulty} {n}", "alternatives": [f"{difficulty}-{n}x"],
                          "hint": f"clue {n}", "difficulty": difficulty, "category": "Test"})
    return cards


def difficulties(state, cards):
    by_key = {card["key"]: card["difficulty"] for card in cards}
    return [by_key[key] for key in state["puzzles"]]


class Play:
    """A game in progress: each step returns the new state."""

    def __init__(self, cards=None, style="race", round_number=1):
        self.cards = cards or bank()
        self.now = T0
        self.state = GAME.start(self.cards, seed=1)
        if style != self.state["style"]:
            self.do(2, "style", style=style)
        self.do(1, "start")
        while self.state["round"] < round_number:
            self.finish_round()
            self.do(1, "next_round")

    @property
    def card(self):
        return next(card for card in self.cards if card["key"] == self.state["current"]["key"])

    def do(self, slot, action, **payload):
        if action in ("guess", "hint", "give_up", "bet") and "card" not in payload:
            payload["card"] = self.state["current"]["key"]
        self.state = GAME.apply(self.state, action, slot, self.cards, payload=payload, seed=2, now=self.now)
        return self.state

    def guess(self, slot, text):
        return self.do(slot, "guess", text=text)

    def solve(self, slot):
        return self.guess(slot, self.card["answer"])

    def settle(self, ms=0):
        self.now += ms
        self.state = GAME.settle(self.state, self.cards, now=self.now)
        return self.state

    def view(self, slot):
        return GAME.view(self.state, slot)

    def end_puzzle(self):
        """Both give up, then both tap Next (in the bet round, after the
        look runs out with no bet)."""
        if self.state["phase"] == "betting":
            self.settle(self.state["look_until"] - self.now)
        for slot in (1, 2):
            if self.state["phase"] == "guessing":
                self.do(slot, "give_up")
        self.do(1, "next")
        return self.do(2, "next")

    def finish_round(self):
        while self.state["phase"] != "round_over":
            self.end_puzzle()


class StartTests(SimpleTestCase):
    def test_the_start_screen_offers_race_by_default_and_the_last_pick_wins(self):
        cards = bank()
        state = GAME.start(cards, seed=1)
        self.assertEqual((state["phase"], state["style"], state["round"]), ("choosing", "race", 1))
        self.assertEqual(GAME.view(state, 2)["style"], "race")
        state = GAME.apply(state, "style", 1, cards, payload={"style": "team"}, now=T0)
        self.assertEqual(GAME.view(state, 2)["style"], "team")  # The other sees the choice live.
        state = GAME.apply(state, "style", 2, cards, payload={"style": "race"}, now=T0)
        state = GAME.apply(state, "start", 1, cards, now=T0)
        self.assertEqual((state["phase"], state["style"]), ("guessing", "race"))
        with self.assertRaises(ActionInvalid):  # Changing it mid-game goes through Reset.
            GAME.apply(state, "style", 1, cards, payload={"style": "team"}, now=T0)
        with self.assertRaises(ActionInvalid):
            GAME.apply(GAME.start(cards, seed=1), "style", 1, cards, payload={"style": "solo"}, now=T0)

    def test_each_player_sees_who_picked_the_style(self):
        cards = bank()
        state = GAME.start(cards, seed=1)
        self.assertIsNone(GAME.view(state, 1)["style_by"])  # The default: nobody has picked yet.
        state = GAME.apply(state, "style", 2, cards, payload={"style": "team"}, now=T0)
        self.assertEqual((GAME.view(state, 1)["style_by"], GAME.view(state, 2)["style_by"]), ("partner", "you"))
        state = GAME.apply(state, "style", 1, cards, payload={"style": "race"}, now=T0)
        self.assertEqual(GAME.view(state, 2)["style_by"], "partner")
        state = GAME.apply(state, "reset", 1, cards, now=T0)
        self.assertIsNone(GAME.view(state, 2)["style_by"])

    def test_the_game_end_has_every_rounds_score(self):
        play = Play(bank(easy=20, medium=20, hard=20))
        play.solve(1)
        play.do(2, "give_up")
        play.do(1, "next")
        play.do(2, "next")
        play.finish_round()
        play.do(1, "next_round")
        play.finish_round()
        self.assertEqual(play.view(2)["rounds_played"], [{"mine": 0, "partner": 2}, {"mine": 0, "partner": 0}])
        team = Play(bank(easy=20, medium=20, hard=20), style="team")
        team.solve(2)
        team.do(1, "next")
        team.do(2, "next")
        team.finish_round()
        self.assertEqual(team.view(1)["rounds_played"], [{"team": 2}])

    def test_round_one_is_five_easy_four_medium_one_hard_easiest_first_with_a_timer(self):
        play = Play()
        self.assertEqual(difficulties(play.state, play.cards), ["easy"] * 5 + ["medium"] * 4 + ["hard"])
        view = play.view(1)
        self.assertEqual((view["round"], view["number"], view["total"], view["phase"]), (1, 1, 10, "guessing"))
        self.assertEqual((view["deadline"], view["seconds"]), (T0 + 45_000, 45))
        self.assertEqual(view["current"]["words"], 3)  # "The easy 0", counted from the main answer.
        for _ in range(5):
            play.end_puzzle()
        self.assertEqual((play.view(1)["seconds"], play.view(1)["deadline"]), (60, T0 + 60_000))
        for _ in range(4):
            play.end_puzzle()
        self.assertEqual(play.view(1)["seconds"], 75)

    def test_three_rounds_make_a_game_then_new_game_and_reset(self):
        play = Play(bank(easy=20, medium=20, hard=20))
        with self.assertRaises(ActionInvalid):
            play.do(1, "next_round")  # Not before the round is over.
        play.finish_round()
        play.do(2, "next_round")
        self.assertEqual((play.state["round"], difficulties(play.state, play.cards)),
                         (2, ["medium"] * 5 + ["hard"] * 5))
        play.finish_round()
        play.do(1, "next_round")
        self.assertEqual((play.state["round"], Counter(difficulties(play.state, play.cards))),
                         (3, {"medium": 5, "hard": 5}))
        play.finish_round()
        self.assertTrue(play.view(1)["game_over"])
        with self.assertRaises(ActionInvalid):
            play.do(1, "next_round")  # A fourth round is a new game.
        play.do(2, "new_game")
        self.assertEqual((play.state["round"], play.state["phase"], play.state["style"]), (1, "guessing", "race"))
        self.assertEqual(difficulties(play.state, play.cards), ["easy"] * 5 + ["medium"] * 4 + ["hard"])
        play.do(1, "reset")
        self.assertEqual((play.state["phase"], play.state["round"]), ("choosing", 1))

    def test_after_a_reset_the_other_player_is_told_the_style_changed(self):
        play = Play()
        play.do(1, "reset")
        self.assertIsNone(play.view(2)["style_notice"])
        play.do(1, "style", style="team")
        self.assertEqual(play.view(2)["style_notice"], {"style": "team"})
        self.assertIsNone(play.view(1)["style_notice"])  # Ann made the change.
        play.do(2, "start")
        self.assertEqual(play.view(2)["style_notice"], {"style": "team"})  # Still there once playing.
        play.end_puzzle()
        self.assertIsNone(play.view(2)["style_notice"])
        back = Play()
        back.do(1, "reset")
        back.do(1, "style", style="race")  # The same style again: nothing changed.
        self.assertIsNone(back.view(2)["style_notice"])

    def test_no_repeats_until_the_bank_runs_out_then_it_starts_over(self):
        import random

        cards = bank(easy=10, medium=8, hard=2)
        first, used = pick_round(cards, 1, [], random.Random(1))
        second, used = pick_round(cards, 1, used, random.Random(2))
        self.assertFalse(set(first) & set(second))  # 20 puzzles: two rounds without a repeat.
        third, _ = pick_round(cards, 1, used, random.Random(3))
        self.assertEqual(len(third), 10)  # The bank ran out: it starts over.

    def test_a_short_difficulty_is_filled_from_the_nearest(self):
        import random

        play = Play(bank(easy=2, medium=10, hard=10))
        self.assertEqual(Counter(difficulties(play.state, play.cards)), {"easy": 2, "medium": 7, "hard": 1})
        hard_short = bank(easy=10, medium=10, hard=1)
        later, _ = pick_round(hard_short, 2, [], random.Random(1))
        self.assertEqual(Counter(c["difficulty"] for c in hard_short if c["key"] in later), {"medium": 9, "hard": 1})


class RaceTests(SimpleTestCase):
    def test_the_first_correct_gets_full_points_and_the_second_half_rounded_up(self):
        play = Play()
        answer = play.card["answer"]  # "The easy <n>"
        play.guess(2, "the EASY " + answer.split()[-1] + "!")  # Cleaned like the answer: case, punctuation, "the".
        self.assertEqual(play.state["phase"], "guessing")  # Ann can still solve it.
        self.assertEqual(play.state["scores"], {"1": 0, "2": 2})
        play.guess(1, play.card["alternatives"][0].upper())
        self.assertEqual(play.state["scores"], {"1": 1, "2": 2})  # Half of 2.
        self.assertEqual(play.state["phase"], "reveal")
        outcome = play.view(1)["outcome"]
        self.assertEqual((outcome["answer"], outcome["my_points"], outcome["partner_points"]), (answer, 1, 2))
        self.assertEqual(outcome["solved"], [{"who": "partner", "place": 1}, {"who": "you", "place": 2}])

    def test_half_of_three_rounds_up_to_two(self):
        play = Play()
        for _ in range(5):
            play.end_puzzle()
        play.solve(1)
        play.solve(2)
        self.assertEqual(play.state["scores"], {"1": 3, "2": 2})

    def test_the_final_puzzle_is_worth_double_for_both(self):
        play = Play()
        for _ in range(9):
            play.end_puzzle()
        self.assertTrue(play.view(1)["final"])
        self.assertEqual(play.view(1)["points"], 8)  # Hard 4, doubled.
        play.solve(2)
        play.solve(1)
        self.assertEqual(play.state["scores"], {"1": 4, "2": 8})

    def test_the_owners_worked_examples_in_a_real_round_two(self):
        # Hard final (4 x 2 = 8), both with the hint (2): first 8 - 2 = 6, second ceil(8 / 2) - 2 = 2.
        play = Play(bank(easy=20, medium=20, hard=20), round_number=2)
        for _ in range(9):
            play.end_puzzle()
        self.assertEqual((play.view(1)["final"], play.card["difficulty"], play.view(1)["points"]), (True, "hard", 8))
        play.do(1, "hint")
        play.do(2, "hint")
        play.solve(1)
        play.solve(2)
        self.assertEqual(play.view(1)["outcome"]["my_points"], 6)
        self.assertEqual(play.view(1)["outcome"]["partner_points"], 2)
        # Easy final in round 2 (a bank of easy puzzles only fills it): 2 x 2 = 4, hint 2.
        # First 4 - 2 = 2; second ceil(4 / 2) - 2 = 0, so 1.
        easy = Play(bank(easy=30, medium=0, hard=0), round_number=2)
        for _ in range(9):
            easy.end_puzzle()
        self.assertEqual((easy.view(1)["final"], easy.card["difficulty"], easy.view(1)["points"]), (True, "easy", 4))
        easy.do(1, "hint")
        easy.do(2, "hint")
        easy.solve(2)
        easy.solve(1)
        self.assertEqual((easy.view(2)["outcome"]["my_points"], easy.view(2)["outcome"]["partner_points"]), (2, 1))

    def test_a_hint_costs_its_asker_one_in_round_one_and_two_later_but_never_below_one(self):
        play = Play()
        play.do(1, "hint")
        self.assertEqual(play.view(1)["hint"], play.card["hint"])
        play.solve(1)
        play.solve(2)
        self.assertEqual(play.state["scores"], {"1": 1, "2": 1})  # Easy 2 - 1; half of 2, no hint.
        later = Play(bank(easy=20, medium=20, hard=20), round_number=2)
        self.assertEqual(later.view(1)["hint_cost"], 2)
        later.do(2, "hint")
        later.solve(2)
        self.assertEqual(later.state["scores"]["2"], 1)  # Medium 3 - 2.
        with self.assertRaises(ActionInvalid):
            later.do(2, "hint")  # Once is enough.

    def test_three_tries_each_and_a_try_after_that_is_refused(self):
        play = Play()
        for _ in range(3):
            play.guess(1, "nope")
        self.assertEqual(play.view(1)["tries_left"], 0)
        with self.assertRaises(ActionInvalid):
            play.guess(1, "once more")
        self.assertEqual(play.state["phase"], "guessing")  # Ben keeps going.
        for _ in range(3):
            play.guess(2, "no idea")
        outcome = play.view(1)["outcome"]
        self.assertEqual((play.state["phase"], outcome["solved"], outcome["my_points"]), ("reveal", [], 0))

    def test_so_close_costs_no_try_three_times_then_it_is_a_wrong_try(self):
        play = Play()  # "The easy 0": "easy0", five letters.
        play.guess(1, "easy9")
        mine = play.view(1)
        self.assertEqual((mine["tries_left"], mine["close_left"], mine["guesses"][-1]["result"]),
                         (3, 2, "close"))
        play.guess(1, "easy 8")
        play.guess(1, "easy-7")
        play.guess(1, "easy6")  # The fourth.
        mine = play.view(1)
        self.assertEqual((mine["tries_left"], mine["close_left"], mine["guesses"][-1]["result"]),
                         (2, 0, "wrong"))
        self.assertEqual(play.view(2)["close_left"], 3)  # Ben has his own three.
        play.guess(1, "something else")
        self.assertEqual(play.view(1)["guesses"][-1]["result"], "wrong")

    def test_giving_up_ends_only_your_own_part(self):
        play = Play()
        play.do(1, "give_up")
        self.assertEqual(play.state["phase"], "guessing")
        with self.assertRaises(ActionInvalid):
            play.guess(1, "too late")
        self.assertEqual(play.view(2)["partner"]["out"], True)
        play.solve(2)
        self.assertEqual(play.state["phase"], "reveal")  # Everyone is solved or out.
        self.assertEqual(play.state["scores"], {"1": 0, "2": 2})

    def test_after_one_solves_the_other_plays_on_without_the_answer(self):
        play = Play()
        answer = play.card["answer"]
        play.guess(1, play.card["alternatives"][0])  # Solved, without typing the answer as written.
        ben = play.view(2)
        self.assertEqual(ben["partner"], {"guessed": 1, "hinted": False, "solved": True, "out": False,
                                          "tries_left": 3})  # A correct guess uses no try.
        self.assertIsNone(ben["outcome"])
        self.assertNotIn(answer.casefold(), json.dumps(ben).casefold())
        ann = play.view(1)
        self.assertIsNone(ann["outcome"])  # Ann sees only what she typed until the reveal.
        self.assertNotIn(answer, json.dumps(ann))  # Not the answer as written ("The easy <n>").
        play.guess(2, "wrong")
        play.do(2, "give_up")
        self.assertEqual(play.view(2)["outcome"]["answer"], answer)

    def test_streaks_count_solved_puzzles_and_a_miss_starts_again(self):
        play = Play()
        play.guess(1, "wrong first")  # Still solved: not a miss.
        play.solve(1)
        play.do(2, "hint")
        play.solve(2)  # Second place, with a hint: still counts.
        play.do(1, "next")
        play.do(2, "next")
        for _ in range(2):
            play.solve(1)
            play.solve(2)
            play.do(1, "next")
            play.do(2, "next")
        self.assertEqual((play.view(1)["streak"], play.view(1)["on_fire"]), (3, True))
        self.assertEqual(play.view(1)["partner_streak"], 3)
        play.solve(1)
        play.do(2, "give_up")  # A miss for Ben.
        self.assertEqual((play.view(1)["streak"], play.view(2)["streak"], play.view(2)["on_fire"]), (4, 0, False))

    def test_the_round_and_game_winners(self):
        play = Play(bank(easy=20, medium=20, hard=20))
        play.solve(1)
        play.do(2, "give_up")
        play.do(1, "next")
        play.do(2, "next")
        play.finish_round()
        self.assertEqual((play.view(1)["round_winner"], play.view(2)["round_winner"]), ("you", "partner"))
        self.assertEqual(len(play.view(1)["results"]), 10)
        self.assertFalse(play.view(1)["game_over"])
        play.do(1, "next_round")
        play.solve(2)
        play.do(1, "give_up")
        play.do(1, "next")
        play.do(2, "next")
        play.finish_round()  # Round 2: Ben 3, Ann 0. The game so far: Ann 2, Ben 3.
        play.do(1, "next_round")
        play.finish_round()
        view = play.view(1)
        self.assertEqual((view["game_over"], view["game_winner"], view["totals"]),
                         (True, "partner", {"mine": 2, "partner": 3}))
        play.do(2, "new_game")
        self.assertEqual((play.view(1)["totals"], play.view(1)["round"]), ({"mine": 0, "partner": 0}, 1))

    def test_a_tied_game(self):
        play = Play()
        for _ in range(3):
            play.finish_round()
            if play.state["round"] < 3:
                play.do(1, "next_round")
        self.assertEqual((play.view(1)["game_winner"], play.view(1)["round_winner"]), ("tie", "tie"))

    def test_bad_guesses_are_refused_and_cost_nothing(self):
        play = Play()
        for text in ["", "   ", "!!!", "x" * 101, None, 5]:
            with self.subTest(text=text), self.assertRaises(ActionInvalid):
                play.guess(1, text)
        self.assertEqual(play.view(1)["tries_left"], 3)
        with self.assertRaises(ActionInvalid):
            play.do(1, "guess", card="e:hard0", text="x")  # Another puzzle.


class TeamTests(SimpleTestCase):
    def test_five_tries_between_them_and_both_see_every_guess(self):
        play = Play(style="team")
        play.guess(1, "first idea")
        play.guess(2, "second idea")
        for view, mine, theirs in ((play.view(1), "you", "partner"), (play.view(2), "partner", "you")):
            self.assertEqual(view["guesses"], [{"by": mine, "text": "first idea", "result": "wrong"},
                                               {"by": theirs, "text": "second idea", "result": "wrong"}])
            self.assertEqual(view["tries_left"], 3)
        for text in ("three", "four"):
            play.guess(1, text)
        play.guess(2, "five")
        self.assertEqual((play.state["phase"], play.view(1)["outcome"]["team_points"]), ("reveal", 0))

    def test_one_award_one_shared_hint_and_its_cost_once(self):
        play = Play(style="team")
        play.do(1, "hint")
        self.assertEqual(play.view(2)["hint"], play.card["hint"])  # Teammates both see it.
        with self.assertRaises(ActionInvalid):
            play.do(2, "hint")
        play.solve(2)
        self.assertEqual((play.state["phase"], play.state["team"]), ("reveal", 1))  # Easy 2 - 1, once.
        self.assertEqual(play.view(1)["outcome"]["team_points"], 1)
        for _ in range(9):  # The first only moves on from this reveal.
            play.end_puzzle()
        self.assertTrue(play.view(1)["final"])
        play.solve(1)
        self.assertEqual(play.state["team"], 9)  # The final puzzle: hard 4, doubled.

    def test_so_close_is_shown_to_both_and_limited_per_player(self):
        play = Play(style="team")
        for text in ("easy9", "easy8", "easy7"):
            play.guess(1, text)
        play.guess(2, "easy6")  # The bank's answers stop at 5: these are only ever close.
        self.assertEqual([g["result"] for g in play.view(2)["guesses"]], ["close"] * 4)
        self.assertEqual((play.view(1)["close_left"], play.view(2)["close_left"], play.view(1)["tries_left"]),
                         (0, 2, 5))
        play.guess(1, "easy8")
        self.assertEqual((play.view(1)["guesses"][-1]["result"], play.view(1)["tries_left"]), ("wrong", 4))

    def test_ending_early_needs_both_to_give_up(self):
        play = Play(style="team")
        play.do(1, "give_up")
        self.assertEqual(play.state["phase"], "guessing")
        self.assertTrue(play.view(2)["partner_gave_up"])
        play.guess(1, "still trying")  # Giving up is a vote, not a lock.
        play.do(2, "give_up")
        self.assertEqual((play.state["phase"], play.view(1)["outcome"]["team_points"]), ("reveal", 0))

    def test_the_team_streak(self):
        play = Play(style="team")
        for _ in range(3):
            play.solve(2)
            play.do(1, "next")
            play.do(2, "next")
        self.assertEqual((play.view(1)["streak"], play.view(1)["on_fire"]), (3, True))
        play.end_puzzle()
        self.assertEqual(play.view(2)["streak"], 0)

    def test_scores_and_the_game_total(self):
        play = Play(style="team")
        play.solve(1)
        play.do(1, "next")
        play.do(2, "next")
        play.finish_round()
        play.do(2, "next_round")
        self.assertEqual((play.view(1)["team_score"], play.view(1)["team_total"]), (0, 2))


class TimerTests(SimpleTestCase):
    def test_a_guess_after_the_deadline_is_refused(self):
        play = Play()
        play.now = T0 + 45_000
        with self.assertRaisesRegex(ActionInvalid, "Time's up"):
            play.guess(1, play.card["answer"])

    def test_times_up_reveals_the_answer_and_the_unsolved_score_nothing(self):
        play = Play()
        answer = play.card["answer"]
        play.solve(1)
        self.assertEqual(play.settle(44_999)["phase"], "guessing")  # Not yet.
        play.settle(1)
        outcome = play.view(2)["outcome"]
        self.assertEqual((play.state["phase"], outcome["timed_out"], outcome["answer"]), ("reveal", True, answer))
        self.assertEqual(play.state["scores"], {"1": 2, "2": 0})
        self.assertEqual(play.state["reveal_until"], play.now + 3_000)
        self.assertEqual(play.view(2)["streak"], 0)

    def test_the_reveal_moves_on_by_itself_or_sooner_when_both_tap_next(self):
        play = Play()
        play.end_puzzle()  # Both tapped Next.
        self.assertEqual((play.state["phase"], play.state["index"]), ("guessing", 1))
        for slot in (1, 2):
            play.do(slot, "give_up")
        play.do(1, "next")
        self.assertEqual(play.state["phase"], "reveal")  # One tap isn't enough.
        self.assertEqual(play.view(2)["ready"], {"mine": False, "partner": True})
        self.assertEqual(play.settle(2_999)["phase"], "reveal")
        play.settle(1)
        self.assertEqual((play.state["phase"], play.state["index"]), ("guessing", 2))
        self.assertEqual(play.state["deadline"], play.now + 45_000)  # A full timer from now.

class ReadyTests(SimpleTestCase):
    """Owner, 2026-11-28: when a puzzle or reveal is settled while nobody was
    online, the next puzzle's timer waits on a "Ready?" screen. An open page
    nudges the server the moment its timer reaches 0; a settle more than 10
    seconds late means no page was there."""

    def test_a_puzzle_settled_late_shows_its_reveal_then_waits_for_both(self):
        play = Play()
        answer = play.card["answer"]
        play.settle(45_000 + 10_001)  # Nobody nudged: settled on the next read.
        self.assertEqual((play.state["phase"], play.view(1)["outcome"]["answer"]), ("reveal", answer))
        play.settle(3_000)
        view = play.view(1)
        self.assertEqual((view["phase"], view["number"], view["deadline"], view["current"]), ("ready", 2, None, None))
        self.assertEqual(view["previous"]["answer"], answer)  # The last puzzle, for the Ready screen.
        self.assertEqual(play.settle(10**9)["phase"], "ready")  # No timer runs while it waits.
        play.do(1, "ready")
        self.assertEqual((play.state["phase"], play.view(2)["ready"]), ("ready", {"mine": False, "partner": True}))
        play.do(2, "ready")
        self.assertEqual((play.state["phase"], play.state["index"]), ("guessing", 1))
        self.assertEqual(play.state["deadline"], play.now + 45_000)  # The timer starts now.

    def test_a_reveal_settled_late_goes_straight_to_ready(self):
        play = Play()
        for slot in (1, 2):
            play.do(slot, "give_up")
        play.settle(3_000 + 10_001)
        self.assertEqual((play.state["phase"], play.view(2)["number"]), ("ready", 2))

    def test_on_time_is_up_to_ten_seconds_late(self):
        play = Play()
        play.settle(45_000 + 10_000)  # A slow connection, but a page was there.
        play.settle(3_000)
        self.assertEqual(play.state["phase"], "guessing")
        self.assertEqual(play.state["deadline"], play.now + 45_000)
        for slot in (1, 2):
            play.do(slot, "give_up")
        play.settle(3_000 + 10_000)  # The reveal too: 10 seconds late is still on time.
        self.assertEqual(play.state["phase"], "guessing")

    def test_one_can_start_without_the_other(self):
        play = Play()
        play.settle(10**7)
        play.settle(3_000)
        play.do(2, "start_alone")
        self.assertEqual((play.state["phase"], play.state["deadline"]), ("guessing", play.now + 45_000))

    def test_both_tapping_next_during_a_late_reveal_means_both_are_here(self):
        play = Play()
        play.settle(10**7)
        play.do(1, "next")
        play.do(2, "next")
        self.assertEqual(play.state["phase"], "guessing")
        for slot in (1, 2):
            play.do(slot, "give_up")
        play.settle(3_000)  # This reveal ran out on time: no "Ready?" now.
        self.assertEqual(play.state["phase"], "guessing")

    def test_after_the_last_puzzle_the_round_simply_ends(self):
        play = Play()
        for _ in range(9):
            play.end_puzzle()
        play.settle(10**7)
        play.settle(3_000)
        self.assertEqual(play.state["phase"], "round_over")

    def test_only_the_right_actions_at_the_right_time(self):
        play = Play()
        for action in ("ready", "start_alone"):
            with self.assertRaises(ActionInvalid):
                play.do(1, action)  # Not while guessing.
        play.settle(10**7)
        play.settle(3_000)
        with self.assertRaises(ActionInvalid):
            play.do(1, "guess", card=play.state["puzzles"][1], text="x")
        with self.assertRaises(ActionInvalid):
            play.do(1, "next")


class PresenceReadyTests(SimpleTestCase):
    """Owner, 2026-11-28: when a puzzle is about to start and the other player
    isn't present in the space, it waits on "Ready?" too. The service says
    who is present (play.services); these pass it in by hand."""

    def test_one_present_one_away_waits_on_ready_until_both_tap_it(self):
        cards = bank()
        state = GAME.apply(GAME.start(cards, seed=1), "start", 1, cards, seed=2, now=T0, present={"1"})
        self.assertEqual((state["phase"], state["index"], state["deadline"], state["current"]), ("ready", 0, None, None))
        state = GAME.apply(state, "ready", 1, cards, now=T0 + 1, present={"1"})
        self.assertEqual(state["phase"], "ready")
        state = GAME.apply(state, "ready", 2, cards, now=T0 + 9_000, present={"1", "2"})  # Ben came back.
        self.assertEqual((state["phase"], state["index"], state["deadline"]), ("guessing", 0, T0 + 9_000 + 45_000))

    def test_both_present_never_waits(self):
        cards = bank()
        state = GAME.apply(GAME.start(cards, seed=1), "start", 1, cards, seed=2, now=T0, present={"1", "2"})
        self.assertEqual(state["phase"], "guessing")
        for slot in (1, 2):
            state = GAME.apply(state, "give_up", slot, cards, payload={"card": state["current"]["key"]}, now=T0,
                               present={"1", "2"})
        self.assertEqual(GAME.settle(state, cards, now=T0 + 3_000, present={"1", "2"})["phase"], "guessing")

    def test_a_reveal_ending_on_time_waits_if_the_other_has_gone(self):
        play = Play()
        for slot in (1, 2):
            play.do(slot, "give_up")
        state = GAME.settle(play.state, play.cards, now=T0 + 3_000, present={"1"})
        self.assertEqual((state["phase"], state["index"]), ("ready", 1))
        self.assertEqual(GAME.apply(state, "start_alone", 1, play.cards, now=T0 + 4_000)["deadline"], T0 + 49_000)

    def test_a_new_round_and_a_new_game_wait_too(self):
        play = Play()
        play.finish_round()
        state = GAME.apply(play.state, "next_round", 1, play.cards, seed=3, now=T0, present={"1"})
        self.assertEqual((state["phase"], state["round"], state["index"]), ("ready", 2, 0))

    def test_both_tapping_next_shows_both_are_here(self):
        play = Play()
        for slot in (1, 2):
            play.do(slot, "give_up")
        play.do(1, "next")
        state = GAME.apply(play.state, "next", 2, play.cards, now=T0, present={"1"})  # Presence lagging behind.
        self.assertEqual(state["phase"], "guessing")


class TimerEdgeTests(SimpleTestCase):
    def test_nothing_runs_out_on_the_start_screen_or_between_rounds(self):
        cards = bank()
        state = GAME.start(cards, seed=1)
        self.assertEqual(GAME.settle(state, cards, now=T0 * 9), state)
        play = Play()
        play.finish_round()
        self.assertEqual(play.settle(10**9)["phase"], "round_over")


class SecretTests(SimpleTestCase):
    """What each player is sent: never the answer before the reveal; in
    Race, never the other's guesses or hint."""

    @staticmethod
    def sent(play, slot):
        return json.dumps(play.view(slot)).casefold()

    def test_the_answer_is_never_sent_before_the_reveal(self):
        for style in ("race", "team"):
            with self.subTest(style):
                play = Play(style=style)
                card = play.card
                play.do(1, "hint")
                play.guess(2, "wrong")
                play.do(1, "give_up")
                for slot in (1, 2):
                    self.assertNotIn(card["answer"].casefold(), self.sent(play, slot))
                    self.assertNotIn(card["alternatives"][0], self.sent(play, slot))
                self.assertNotIn("answer", json.dumps(play.state["current"]))  # Not even stored with it.
                play.do(2, "give_up")
                self.assertIn(card["answer"].casefold(), self.sent(play, 1))

    def test_in_race_no_guess_or_hint_text_reaches_the_partner(self):
        play = Play()
        play.do(1, "hint")
        play.guess(1, "my secret try")
        play.guess(1, "easy9")  # So close: still private.
        ben = self.sent(play, 2)
        for secret in ("my secret try", "easy9", play.card["hint"]):
            self.assertNotIn(secret, ben)
        self.assertEqual(play.view(2)["partner"], {"guessed": 2, "hinted": True, "solved": False, "out": False,
                                                   "tries_left": 2})
        self.assertEqual([g["text"] for g in play.view(1)["guesses"]], ["my secret try", "easy9"])

    def test_guesses_go_when_the_puzzle_moves_on_or_the_game_is_left(self):
        for style in ("race", "team"):
            with self.subTest(style):
                play = Play(style=style)
                play.guess(1, "first try")
                self.assertNotIn("first try", json.dumps(GAME.forget_answers(play.state)))
                play.end_puzzle()
                self.assertNotIn("first try", json.dumps(play.state))


def both_present(test, couple, *users):
    """Both players' pages are open in the space (chat.presence)."""
    from chat import presence

    presence.reset()
    test.addCleanup(presence.reset)
    for user in users:
        presence.join(user.pk, couple.pk, f"test-{user.pk}")


@mock.patch("play.modes.notify")
class PresenceServiceTests(TestCase):
    """Presence as the service sees it: connected in the space now, or gone
    less than 10 seconds ago (a reload or a quick reconnect)."""

    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.clock = mock.patch("play.services.now_ms", return_value=T0)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        both_present(self, self.couple, self.ann)  # Only Ann, to begin with.

    def start(self):
        modes.start(self.ann, self.couple, "emoji")
        room = services.room_for(self.ann, self.couple, "emoji_decoder", "emoji")
        services.apply_action(self.ann, room.pk, "start", room.version, str(uuid.uuid4()))
        room.refresh_from_db()
        return room

    def act(self, user, room, action):
        services.apply_action(user, room.pk, action, room.version, str(uuid.uuid4()))
        room.refresh_from_db()
        return room

    def test_one_present_and_one_away_shows_ready(self, _):
        room = self.start()
        self.assertEqual((room.state["phase"], room.state["deadline"]), ("ready", None))

    def test_both_present_starts_at_once(self, _):
        from chat import presence

        presence.join(self.ben.pk, self.couple.pk, "ben-page")
        room = self.start()
        self.assertEqual((room.state["phase"], room.state["deadline"]), ("guessing", T0 + 45_000))

    def test_the_partner_returns_both_tap_ready_and_the_server_starts_the_timer(self, _):
        from chat import presence

        room = self.start()
        room = self.act(self.ann, room, "ready")
        self.assertEqual(room.state["phase"], "ready")
        presence.join(self.ben.pk, self.couple.pk, "ben-page")
        self.now.return_value = T0 + 20_000
        room = self.act(self.ben, room, "ready")
        self.assertEqual((room.state["phase"], room.state["deadline"]), ("guessing", T0 + 20_000 + 45_000))

    def test_whoever_acts_is_present(self, _):
        from chat import presence

        presence.reset()  # Ann's chat hasn't connected (yet); Ben's has.
        presence.join(self.ben.pk, self.couple.pk, "ben-page")
        self.assertEqual(self.start().state["phase"], "guessing")  # Ann tapped Start: she's here.

    def test_a_reconnect_within_the_grace_counts_as_present(self, _):
        Membership.objects.filter(user=self.ben).update(last_seen_at=timezone.now() - timedelta(seconds=5))
        self.assertEqual(self.start().state["phase"], "guessing")

    def test_gone_longer_than_the_grace_is_away(self, _):
        Membership.objects.filter(user=self.ben).update(last_seen_at=timezone.now() - timedelta(seconds=11))
        self.assertEqual(self.start().state["phase"], "ready")

    def test_a_reveal_that_ends_on_time_waits_if_the_partner_has_left(self, _):
        from chat import presence

        presence.join(self.ben.pk, self.couple.pk, "ben-page")
        room = self.start()
        for user in (self.ann, self.ben):
            services.apply_action(user, room.pk, "give_up", room.version, str(uuid.uuid4()),
                                  {"card": room.state["current"]["key"]})
            room.refresh_from_db()
        presence.leave(self.ben.pk, self.couple.pk, "ben-page")
        Membership.objects.filter(user=self.ben).update(last_seen_at=timezone.now() - timedelta(minutes=1))
        self.now.return_value = T0 + 3_000  # Ann's page nudges when the reveal ends.
        room = self.act(self.ann, room, "tick")
        self.assertEqual((room.state["phase"], room.state["index"]), ("ready", 1))


@mock.patch("play.modes.notify")
class ServiceTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.clock = mock.patch("play.services.now_ms", return_value=T0)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        both_present(self, self.couple, self.ann, self.ben)

    def room(self, style="race"):
        modes.start(self.ann, self.couple, "emoji")
        room = services.room_for(self.ann, self.couple, "emoji_decoder", "emoji")
        if style != "race":
            room = self.act(self.ben, room, "style", style=style)
        return self.act(self.ann, room, "start")

    def act(self, user, room, action, **payload):
        room.refresh_from_db()
        if action in ("guess", "hint", "give_up"):
            payload["card"] = room.state["current"]["key"]
        services.apply_action(user, room.pk, action, room.version, str(uuid.uuid4()), payload or None)
        room.refresh_from_db()
        return room

    @staticmethod
    def answer(room):
        return EmojiPuzzle.objects.get(pk=room.state["current"]["key"][2:]).answer

    def test_a_real_round_from_the_owners_bank(self, _):
        room = self.room()
        by_pk = {f"e:{p.pk}": p for p in EmojiPuzzle.objects.all()}
        self.assertEqual([by_pk[key].difficulty for key in room.state["puzzles"]],
                         ["easy"] * 5 + ["medium"] * 4 + ["hard"])
        room = self.act(self.ben, room, "guess", text=self.answer(room))
        snap = services.snapshot(room, self.ben)
        self.assertEqual((snap["state"]["my_score"], snap["now"]), (2, T0))
        self.assertEqual(services.snapshot(room, self.ann)["state"]["partner_score"], 2)

    def test_no_notifications_and_no_guess_text_in_the_history(self, _):
        for style in ("race", "team"):
            with self.subTest(style):
                room = self.room(style)
                Notification.objects.all().delete()
                room = self.act(self.ann, room, "guess", text="a private wrong guess")
                room = self.act(self.ben, room, "guess", text=self.answer(room))
                self.assertFalse(Notification.objects.exists())
                self.assertNotIn("a private wrong guess", json.dumps(list(RoomEvent.objects.values("payload"))))
                self.act(self.ann, room, "reset")

    def test_both_away_past_the_deadline_then_one_returns(self, _):
        room = self.room()
        room = self.act(self.ann, room, "guess", text=self.answer(room))  # Ann scored, Ben never came.
        events = RoomEvent.objects.filter(room=room).count()
        self.now.return_value = T0 + 3_600_000  # An hour later: nobody was online.
        snap = services.snapshot(GameRoom.objects.get(pk=room.pk), self.ben)
        self.assertEqual(snap["state"]["phase"], "reveal")
        self.assertEqual(snap["state"]["outcome"]["my_points"], 0)
        self.assertEqual(snap["state"]["partner_score"], 2)  # Scored once.
        self.assertEqual(RoomEvent.objects.filter(room=room).count(), events + 1)
        self.assertEqual(RoomEvent.objects.filter(room=room).last().kind, "settle")
        services.snapshot(GameRoom.objects.get(pk=room.pk), self.ann)  # Another read: nothing more to do.
        self.assertEqual(RoomEvent.objects.filter(room=room).count(), events + 1)
        room.refresh_from_db()
        self.assertEqual(room.state["scores"], {"1": 2, "2": 0})

    def test_after_an_expired_reveal_the_timer_waits_until_both_are_ready(self, _):
        room = self.room()
        room = self.act(self.ann, room, "give_up")
        room = self.act(self.ben, room, "give_up")
        self.now.return_value = T0 + 3_600_000  # Both left during the reveal; Ann comes back an hour later.
        state = services.snapshot(GameRoom.objects.get(pk=room.pk), self.ann)["state"]
        self.assertEqual((state["phase"], state["number"], state["deadline"]), ("ready", 2, None))
        room = self.act(self.ann, room, "ready")
        self.now.return_value = T0 + 7_200_000  # Still waiting for Ben: nothing runs out.
        self.assertEqual(services.snapshot(GameRoom.objects.get(pk=room.pk), self.ann)["state"]["phase"], "ready")
        room = self.act(self.ben, room, "ready")
        self.assertEqual((room.state["phase"], room.state["deadline"]), ("guessing", T0 + 7_200_000 + 45_000))

    def test_both_away_past_the_deadline_then_ann_alone_starts_without_ben(self, _):
        room = self.room()
        self.now.return_value = T0 + 3_600_000
        state = services.snapshot(GameRoom.objects.get(pk=room.pk), self.ann)["state"]
        self.assertEqual((state["phase"], state["outcome"]["timed_out"]), ("reveal", True))
        self.now.return_value += 3_000  # Her page's nudge when the reveal ends.
        room.refresh_from_db()
        services.apply_action(self.ann, room.pk, "tick", room.version, str(uuid.uuid4()))
        room.refresh_from_db()
        self.assertEqual(room.state["phase"], "ready")
        room = self.act(self.ann, room, "start_alone")
        self.assertEqual(room.state["deadline"], T0 + 3_603_000 + 45_000)
        self.assertEqual(RoomEvent.objects.filter(room=room, kind="settle").count(), 2)

    def test_the_pages_nudge_settles_and_a_late_guess_is_refused(self, _):
        room = self.room()
        version = room.version
        services.apply_action(self.ann, room.pk, "tick", version, str(uuid.uuid4()))  # Too early: nothing.
        room.refresh_from_db()
        self.assertEqual(room.version, version)
        self.now.return_value = T0 + 45_000
        with self.assertRaises(services.Stale):  # Settled first; the guess was for a puzzle that's over.
            services.apply_action(self.ben, room.pk, "guess", version, str(uuid.uuid4()),
                                  {"card": room.state["current"]["key"], "text": self.answer(room)})
        room.refresh_from_db()
        self.assertEqual((room.state["phase"], room.state["scores"]), ("reveal", {"1": 0, "2": 0}))
        services.apply_action(self.ann, room.pk, "tick", room.version, str(uuid.uuid4()))
        self.assertEqual(RoomEvent.objects.filter(room=room, kind="settle").count(), 1)

    def test_the_old_name_is_gone(self, _):
        self.room()
        self.assertFalse(GameRoom.objects.filter(game="emoji_race").exists())
        with self.assertRaises(services.Invalid):
            services.room_for(self.ann, self.couple, "emoji_race", "emoji")
        self.assertEqual(modes.MODE_GAMES["emoji"], "emoji_decoder")

    def test_keep_it_sweet_and_friends_filters(self, _):
        self.assertEqual(len(EmojiCards(self.couple).all()), 514)
        Membership.objects.filter(user=self.ben).update(comfort="sweet")
        self.assertTrue(all(p.level == "sweet" for p in EmojiPuzzle.objects.filter(
            pk__in=[card["key"][2:] for card in EmojiCards(self.couple).all()])))
        self.assertEqual(len(EmojiCards(self.couple).all()), 512)
        friends = couples.create_space(self.ann, FRIENDS)
        keys = [card["key"][2:] for card in EmojiCards(friends).all()]
        self.assertEqual(len(keys), 476)
        pool = Counter(EmojiPuzzle.objects.filter(pk__in=keys).values_list("difficulty", flat=True))
        self.assertEqual(pool, {"easy": 169, "medium": 203, "hard": 104})  # The Friends pool.
        self.assertFalse(EmojiPuzzle.objects.filter(pk__in=keys, audience="couple_only").exists())
        self.assertFalse(EmojiPuzzle.objects.filter(pk__in=keys, level="spicy").exists())
        couple_only = EmojiPuzzle.objects.filter(audience="couple_only").first()
        self.assertIsNone(EmojiCards(friends).get(f"e:{couple_only.pk}"))

    def test_turning_keep_it_sweet_on_replaces_spicy_puzzles_in_an_open_round(self, _):
        from play import comfort

        spicy = EmojiPuzzle.objects.filter(level="spicy").order_by("pk").first()
        room = self.room()
        state = dict(room.state, puzzles=[*room.state["puzzles"][:5], f"e:{spicy.pk}", *room.state["puzzles"][6:]],
                     kinds=dict(room.state["kinds"], **{f"e:{spicy.pk}": spicy.difficulty}))
        room.state = state
        room.save()
        comfort.set_level(self.ann, self.couple, "sweet")
        room.refresh_from_db()
        self.assertNotIn(f"e:{spicy.pk}", room.state["puzzles"])
        self.assertEqual(len(room.state["puzzles"]), 10)


@skipUnless(connection.vendor == "postgresql", "Real concurrency needs PostgreSQL.")
class SimultaneousTests(TransactionTestCase):
    """Both send the right answer at the same moment: exactly one is first."""

    serialized_rollback = True

    def test_two_correct_guesses_at_once_score_once(self):
        couple, (ann, ben) = make_couple("ann@example.com", "ben@example.com")
        both_present(self, couple, ann, ben)
        with mock.patch("play.modes.notify"):
            modes.start(ann, couple, "emoji")
        room = services.room_for(ann, couple, "emoji_decoder", "emoji")
        services.apply_action(ann, room.pk, "start", room.version, str(uuid.uuid4()))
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
            # Only the one who didn't solve it gives up (in Race the solver is done).
            for user in (ann, ben):
                room.refresh_from_db()
                slot = str(Membership.objects.get(couple=couple, user=user).slot)
                if room.state["phase"] == "guessing" and room.state["players"][slot]["place"] is None:
                    services.apply_action(user, room.pk, "give_up", room.version, str(uuid.uuid4()), {"card": key})
            for user in (ann, ben):
                room.refresh_from_db()
                services.apply_action(user, room.pk, "next", room.version, str(uuid.uuid4()))
