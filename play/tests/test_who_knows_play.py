"""Who Knows Who Best, CP4: the game as a mode of a space
(docs/WHO_KNOWS_PLAN.md §7). Its questions come from the bank
(game.WhoKnowsQuestion): active ones, for the kind of space; it opens on
the play page and the game picker; played through the room service, what
one player sends never reaches the other before the reveal, a retried
request counts once, and a finished round adds to the space's scoreboard
with this game's own rules (solved, badges and titles)."""

import json
import uuid
from unittest import mock

from django.test import TestCase, override_settings
from django.utils.html import escape

from accounts.export import export_for
from chat.tests import make_couple
from couples.models import Couple
from couples.access import space_url
from game.models import PLAY_MODES, WhoKnowsQuestion
from notifications.models import Notification
from play import modes, services
from play.cards import cards_for
from play.games import get_game
from play.games import play_style as ps
from play.games import who_knows_scoring as wk
from play.models import StyleRecord

MODE = "who_knows"


def make_bank(per=6):
    """`per` friends_ok questions of each round and difficulty, plus one
    couple_only, one friends_only and one inactive question per round."""
    WhoKnowsQuestion.objects.all().delete()  # Not the 240 loaded by game 0024.
    number = 0
    for round_, letter in (("about", "A"), ("predict", "P"), ("rank", "R")):
        options = ["One", "Two", "Three", "Four"] if round_ == "rank" else ["One", "Two", "Three"]
        rows = [(difficulty, "friends_ok", True) for difficulty in ("easy", "medium", "hard") for _ in range(per)]
        rows += [("medium", "couple_only", True), ("medium", "friends_only", True), ("medium", "friends_ok", False)]
        for difficulty, audience, active in rows:
            number += 1
            WhoKnowsQuestion.objects.create(
                ref=f"WK-{letter}-{number:03d}", round=round_, audience=audience, difficulty=difficulty,
                category="Food", text=f"Question {number}?", options=options, active=active)


class ModeTests(TestCase):
    def test_it_is_a_mode_of_its_own_playing_this_game(self):
        self.assertEqual(modes.MODE_GAMES[MODE], "who_knows")
        self.assertEqual(dict(PLAY_MODES)[MODE], "Who Knows Who Best")
        self.assertEqual(get_game("who_knows").default_style, ps.TEAM)


class CardsTests(TestCase):
    def setUp(self):
        make_bank()
        self.couple, _ = make_couple("ann@example.com", "ben@example.com")
        self.friends, _ = make_couple("cat@example.com", "dan@example.com")
        Couple.objects.filter(pk=self.friends.pk).update(kind="friends")
        self.friends.refresh_from_db()

    def audiences(self, space):
        keys = [card["key"] for card in cards_for(space, MODE).all()]
        return {WhoKnowsQuestion.objects.get(pk=key[2:]).audience for key in keys}, keys

    def test_a_couples_space_gets_couple_only_and_friends_ok_questions(self):
        audiences, _ = self.audiences(self.couple)
        self.assertEqual(audiences, {"couple_only", "friends_ok"})

    def test_a_friends_space_never_gets_couple_only_questions(self):
        audiences, _ = self.audiences(self.friends)
        self.assertEqual(audiences, {"friends_only", "friends_ok"})

    def test_inactive_questions_are_left_out(self):
        _, keys = self.audiences(self.couple)
        inactive = set(WhoKnowsQuestion.objects.filter(active=False).values_list("pk", flat=True))
        self.assertFalse({int(key[2:]) for key in keys} & inactive)
        self.assertEqual(len(keys), 3 * (3 * 6 + 1))  # Each round: 6 of each difficulty, and the couple_only one.

    def test_a_card_carries_what_the_game_needs(self):
        question = WhoKnowsQuestion.objects.filter(round="rank").first()
        card = cards_for(self.couple, MODE).get(f"w:{question.pk}")
        self.assertEqual(card, {"key": f"w:{question.pk}", "round": "rank", "difficulty": question.difficulty,
                                "category": "Food", "text": question.text, "options": question.options})

    def test_a_card_outside_the_space_or_a_bad_key_is_none(self):
        source = cards_for(self.friends, MODE)
        couple_only = WhoKnowsQuestion.objects.filter(audience="couple_only").first()
        inactive = WhoKnowsQuestion.objects.filter(active=False).first()
        for key in (f"w:{couple_only.pk}", f"w:{inactive.pk}", "w:x", "e:1", "", None):
            with self.subTest(key):
                self.assertIsNone(source.get(key))


@mock.patch("play.modes.notify")
class PageTests(TestCase):
    def setUp(self):
        make_bank()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.client.force_login(self.ann)

    def test_the_play_page_opens_the_game_with_its_rules(self, _):
        response = self.client.get(space_url(self.couple, f"play/?mode={MODE}"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-game="who_knows"')
        self.assertContains(response, 'id="wk-game"')
        self.assertContains(response, "js/who-knows.js")
        for line in get_game("who_knows").rules[ps.TEAM]:
            self.assertContains(response, escape(line))

    def test_the_game_picker_has_it(self, _):
        response = self.client.get(space_url(self.couple, "modes/"))
        self.assertContains(response, f'data-mode="{MODE}"')
        self.assertContains(response, "Who Knows Who Best")


@mock.patch("play.modes.notify")
class PlayTests(TestCase):
    def setUp(self):
        make_bank()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.slot = {self.couple.memberships.get(user=user).slot: user for user in (self.ann, self.ben)}

    def room(self, style_name=None):
        modes.start(self.ann, self.couple, MODE)
        room = services.room_for(self.ann, self.couple, "who_knows", MODE)
        if style_name:
            room = self.act(self.ben, room, "style", style=style_name)
        return self.act(self.ann, room, "start")

    def act(self, user, room, action, request_id=None, **payload):
        room.refresh_from_db()
        if action == "submit":
            payload["card"] = room.state["current"]["key"]
        services.apply_action(user, room.pk, action, room.version, request_id or str(uuid.uuid4()), payload or None)
        room.refresh_from_db()
        return room

    def answer(self, room, right=True):
        current = room.state["current"]
        if current["round"] == "about":
            subject = self.slot[int(current["subject"])]
            guesser = self.ann if subject == self.ben else self.ben
            room = self.act(subject, room, "submit", answer=0)
            return self.act(guesser, room, "submit", guess=0 if right else 1)
        first, second = self.slot[1], self.slot[2]
        if current["round"] == "predict":
            room = self.act(first, room, "submit", answer=0, prediction=1 if right else 2)
            return self.act(second, room, "submit", answer=1, prediction=0 if right else 2)
        room = self.act(first, room, "submit", order=[0, 1, 2, 3], prediction=[3, 2, 1, 0] if right else [0, 1, 2, 3])
        return self.act(second, room, "submit", order=[3, 2, 1, 0], prediction=[0, 1, 2, 3] if right else [3, 2, 1, 0])

    def play_round(self, room, right=True):
        while room.state["phase"] != "round_over":
            room = self.act(self.ann, self.answer(room, right), "next")
        return room

    def record(self):
        return StyleRecord.objects.get(space=self.couple, game="who_knows")

    def test_a_perfect_team_up_round_adds_to_the_scoreboard_with_this_games_rules(self, _):
        room = self.play_round(self.room())
        record = self.record()
        self.assertEqual((record.solved, record.best_round), (10, 20))
        self.assertEqual([badge["key"] for badge in record.badge_list()], [wk.PERFECT_ROUND])
        last = room.state["round_scores"][-1]
        self.assertEqual((last["new_badges"], last["new_title"], last["new_best"]),
                         ([wk.PERFECT_ROUND], "Getting Warmer", True))
        view = services.snapshot(room, self.ann)["state"]
        self.assertEqual(view["news"], {"badges": ["Perfect round"], "title": "Getting Warmer"})

    def test_the_start_screens_shelf_uses_this_games_titles_and_badges(self, _):
        room = self.play_round(self.room())
        room = self.act(self.ann, room, "reset")
        shelf = services.snapshot(room, self.ben)["shelf"]
        self.assertEqual((shelf["title"], shelf["solved"], shelf["next"], shelf["next_title"]),
                         ("Getting Warmer", 10, 50, "Mind Readers"))
        self.assertEqual(shelf["badges"], ["Perfect round"])

    def test_a_race_game_adds_a_win_or_a_tie(self, _):
        room = self.room(ps.RACE)
        for number in range(3):
            if number:
                room = self.act(self.ben, room, "next_round")
            room = self.play_round(room)
        self.assertEqual(room.state["phase"], "round_over")
        self.assertEqual(self.record().race_ties, 1)  # Everyone right: 50 each.

    def test_a_round_with_nothing_right_adds_nothing_but_still_counts_as_played(self, _):
        self.play_round(self.room(), right=False)
        record = self.record()
        self.assertEqual((record.solved, record.best_round, record.badge_list()), (0, 0, []))

    def test_nothing_reaches_the_other_player_before_the_reveal(self, _):
        room = self.room()
        room = self.act(self.ann, self.answer(room), "next")  # Into question 2.
        current = room.state["current"]
        subject = self.slot[int(current["subject"])]
        other = self.ann if subject == self.ben else self.ben
        before = services.snapshot(room, other)
        room = self.act(subject, room, "submit", answer=2)
        after = services.snapshot(room, other)
        self.assertTrue(after["state"]["partner_done"])
        self.assertEqual(dict(before["state"], partner_done=None), dict(after["state"], partner_done=None))
        self.assertEqual(services.snapshot(room, subject)["state"]["mine"], {"answer": 2})

    def test_the_download_shows_no_one_the_others_unrevealed_submission(self, _):
        room = self.room()
        subject = self.slot[int(room.state["current"]["subject"])]
        other = self.ann if subject == self.ben else self.ben
        self.act(subject, room, "submit", answer=2)
        rooms = [r for space in export_for(other)["spaces"] for r in space["game_rooms"] if r["game"] == "who_knows"]
        self.assertEqual(len(rooms), 1)
        self.assertIsNone(rooms[0]["state"]["mine"])
        self.assertTrue(rooms[0]["state"]["partner_done"])

    def test_a_retried_request_counts_once(self, _):
        room = self.room()
        subject = self.slot[int(room.state["current"]["subject"])]
        other = self.ann if subject == self.ben else self.ben
        room = self.act(subject, room, "submit", answer=0)
        request = str(uuid.uuid4())
        key = room.state["current"]["key"]
        services.apply_action(other, room.pk, "submit", room.version, request, {"card": key, "guess": 0})
        room.refresh_from_db()
        version = room.version
        services.apply_action(other, room.pk, "submit", version - 1, request, {"card": key, "guess": 0})
        room.refresh_from_db()
        self.assertEqual((room.version, len(room.state["results"])), (version, 1))
        self.assertEqual(room.state["team"], 1)  # The easy first question, once.

    def test_a_second_submission_is_refused(self, _):
        room = self.room()
        subject = self.slot[int(room.state["current"]["subject"])]
        room = self.act(subject, room, "submit", answer=0)
        with self.assertRaises(services.Invalid):
            self.act(subject, room, "submit", answer=1)

    def test_alerts_say_whose_turn_it_is_and_never_what_was_said(self, _):
        # On since 2026-12-24 (owner); at most one of each kind waits.
        self.play_round(self.room())
        self.assertLessEqual(set(Notification.objects.values_list("kind", flat=True)), {"your_turn", "answers_revealed"})
        waiting = Notification.objects.filter(read_at__isnull=True)
        self.assertEqual(waiting.count(), waiting.values("user", "kind").distinct().count())

    @override_settings(WHO_KNOWS_ALERTS=False)
    def test_the_switch_stops_them(self, _):
        self.play_round(self.room())
        self.assertEqual(Notification.objects.count(), 0)
