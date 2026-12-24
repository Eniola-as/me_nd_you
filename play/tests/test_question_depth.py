"""Questions, light to deep (2026-12-24): either player picks for both."""

import uuid

from django.core.cache import cache
from django.test import Client, TestCase

from chat.tests import make_couple
from couples.models import Couple
from game.models import CustomQuestion, Question
from play import modes, services
from play.cards import cards_for
from play.taste import DEPTHS


class DepthTests(TestCase):
    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        modes.start(self.ann, self.couple, "questions")
        self.room = services.room_for(self.ann, self.couple, "answer_reveal", "questions")

    def act(self, user, action, **payload):
        self.room = services.apply_action(user, self.room.pk, action, self.room.version, str(uuid.uuid4()), payload)
        return self.room.state

    def categories(self, keys):
        return set(Question.objects.filter(pk__in=[k[2:] for k in keys if k[0] == "q"]).values_list("category", flat=True))

    def test_the_rest_of_the_deck_follows_and_what_was_played_stays_played(self):
        for _ in range(3):
            self.act(self.ann, "next")
        played = self.room.state["deck"][:3]
        for depth in ("deep", "light", "personal"):
            state = self.act(self.ben, "depth", depth=depth)
            self.assertEqual(state["deck"][:3], played)
            rest = state["deck"][3:]
            self.assertTrue(self.categories(rest) <= set(DEPTHS[depth][1]))
            self.assertFalse(set(rest) & set(played))
            self.assertEqual(state["current"]["key"], rest[0])
            self.assertEqual(services.snapshot(self.room, self.ann)["state"]["depth"], depth)
        self.assertEqual(self.act(self.ann, "reset")["depth"], "personal")
        whole = self.act(self.ann, "depth", depth="")
        self.assertEqual(len(whole["deck"]), len(cards_for(self.couple, "questions").all()))

    def test_answers_to_a_replaced_question_are_forgotten_and_a_kept_one_keeps_them(self):
        self.act(self.ann, "depth", depth="deep")
        self.act(self.ann, "answer", card=self.room.state["current"]["key"], text="Mine")
        self.assertEqual(self.act(self.ben, "depth", depth="")["answers"], {"1": "Mine"})
        self.assertEqual(self.act(self.ben, "depth", depth="light")["answers"], {})

    def test_topics_left_out_and_friends_spaces_still_hold(self):
        from play import taste

        self.act(self.ann, "depth", depth="deep")
        taste.save(self.ben, self.couple, "", {"deep": "less"})
        self.room.refresh_from_db()
        left = self.categories(self.room.state["deck"][self.room.state["position"]:])
        self.assertFalse(left & {"deep", "deep_us", "turning_toward"})
        self.assertTrue(left <= set(DEPTHS["deep"][1]))
        Couple.objects.filter(pk=self.couple.pk).update(kind="friends")
        friends = cards_for(Couple.objects.get(pk=self.couple.pk), "questions")
        for depth in DEPTHS:
            keys = friends.at_depth(depth)
            self.assertGreater(len(keys), 25)
            self.assertFalse(Question.objects.filter(pk__in=[k[2:] for k in keys], audience="couple_only").exists())

    def test_the_spaces_own_questions_come_at_every_depth(self):
        own = CustomQuestion.objects.create(space=self.couple, author=self.ann, mode="questions", text="Ours?", level="sweet")
        self.assertIn(f"c:{own.pk}", self.act(self.ann, "depth", depth="light")["deck"])

    def test_only_in_questions_and_only_a_known_depth(self):
        for bad in ("deepest", None, 1, ["deep"]):
            with self.subTest(bad), self.assertRaises(services.Invalid):
                self.act(self.ann, "depth", depth=bad)
        client = Client()
        client.force_login(self.ann)
        self.assertContains(client.get(f"/s/{self.couple.pk}/play/?mode=questions"), 'data-depth="deep"')
