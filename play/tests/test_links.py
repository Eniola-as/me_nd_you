"""Links from a game that anyone can open (play.links): what they show, what
they never show, and that a shared drawing stops when it should."""

import json
import uuid
from datetime import timedelta

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from accounts.deletion import purge_due
from chat.tests import make_couple
from couples.for_tests import both_pick
from couples.models import FRIENDS
from game import wavelength
from game.levels import SPICY, SWEET
from game.models import DAILY, EmojiPuzzle, Question, WhoKnowsQuestion
from insights.models import Counter
from play import links, modes, pictures
from play.games import get_game
from play.models import GameRoom, SharedDrawing

STROKES = [{"c": 0, "w": 0, "p": "10102020"}, {"c": 1, "w": 1, "p": "30ff"}]


class PictureTests(SimpleTestCase):
    def test_every_picture_is_a_png_small_enough_for_whatsapp(self):
        long = "Would you rather " + "spend a whole week with no phone at all " * 5
        for made in (pictures.question(long, "What would your person say about this one?", "Pick yours", "green"),
                     pictures.either("Cook together every night", "Never cook again", "We didn't agree"),
                     pictures.drawn(STROKES, [5, 4], 3)):
            self.assertTrue(made.startswith(b"\x89PNG"))
            self.assertLess(len(made), 300_000)


class LinkTests(TestCase):
    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("zannie@example.com", "zbenny@example.com")
        both_pick(self.couple)
        self.client.force_login(self.ann)

    def ask(self, mode, **data):
        return self.client.post(f"/api/s/{self.couple.pk}/share/", {"mode": mode, **data})

    def room(self, mode, state):
        return GameRoom.objects.update_or_create(couple=self.couple, game=modes.MODE_GAMES[mode], variant=mode,
                                                 defaults={"state": state, "status": GameRoom.ACTIVE})[0]

    def path(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        return "/q/" + response.json()["url"].split("/q/")[1]

    def opened(self, path):
        self.client.logout()
        return self.client.get(path)

    def card(self, mode="questions", level=SWEET, text="What made you smile today?", **more):
        question = Question.objects.create(mode=mode, level=level, text=text, **more)
        self.room(mode, {"current": {"key": f"q:{question.pk}", "text": text}})
        return question

    def test_a_question_opens_for_anyone_with_its_picture(self):
        self.card()
        path = self.path(self.ask("questions"))
        page = self.opened(path)
        self.assertContains(page, "What made you smile today?")
        self.assertContains(page, f"{path}card.png")
        self.assertContains(page, 'content="noindex"')
        self.assertContains(page, "/start/?ref=card")
        self.assertNotContains(page, "Zannie")
        picture = self.client.get(f"{path}card.png")
        self.assertEqual(picture["Content-Type"], "image/png")
        self.assertIn("max-age", picture["Cache-Control"])
        self.assertEqual(Counter.objects.get(metric="link_opens:questions").value, 1)
        self.assertEqual(Counter.objects.get(metric="links_made:questions").value, 1)

    def test_would_you_rather_says_only_that_they_didnt_agree(self):
        question = self.card("would", text="Would you rather cook or clean?")
        state = {"current": {"key": f"q:{question.pk}"}, "phase": "revealed", "picks": {"1": "a", "2": "b"}}
        for picks, split in (({"1": "a", "2": "b"}, True), ({"1": "a", "2": "a"}, False), ({"1": "a"}, False)):
            self.client.force_login(self.ann)
            self.room("would", dict(state, picks=picks, phase="revealed" if len(picks) == 2 else "picking"))
            page = self.opened(self.path(self.ask("would")))
            self.assertContains(page, "Cook</button>")
            (self.assertContains if split else self.assertNotContains)(page, "They didn't agree")

    def test_spicy_daily_and_their_own_questions_never_go_out(self):
        for change in ({"level": SPICY}, {"mode": DAILY, "depth": 1}):
            question = Question.objects.create(**{"mode": "questions", "level": SWEET, "text": "Keep this in", **change})
            self.client.force_login(self.ann)
            self.room("questions", {"current": {"key": f"q:{question.pk}", "text": "Keep this in"}})
            page = self.opened(self.path(self.ask("questions")))
            self.assertNotContains(page, "Keep this in")  # The game's own page instead.
            self.assertEqual(self.client.get(f"/q/{links.token('card', question.pk, '')}/").status_code, 404)
        self.client.force_login(self.ann)
        self.room("questions", {"current": {"key": "c:1", "text": "Keep this in"}})
        self.assertNotContains(self.opened(self.path(self.ask("questions"))), "Keep this in")
        self.client.force_login(self.ann)
        self.assertEqual(self.ask("spicy").status_code, 400)

    def test_a_question_made_spicy_later_stops_opening(self):
        question = self.card()
        path = self.path(self.ask("questions"))
        Question.objects.filter(pk=question.pk).update(level=SPICY)
        self.assertEqual(self.opened(path).status_code, 404)
        self.assertEqual(self.client.get(f"{path}card.png").status_code, 404)

    def test_an_address_cant_be_turned_into_another(self):
        real = links.token("card", 1, "")
        other = links.token("card", 2, "")
        mixed = other.split(".")[0] + "." + real.split(".")[1]
        for address in (mixed, "abcd.aaaaaaaaaaaa", real[:-1] + ("a" if real[-1] != "a" else "b")):
            self.assertIsNone(links.read(address))
            self.assertEqual(self.client.get(f"/q/{address}/").status_code, 404)

    def test_an_emoji_puzzle_is_checked_here_and_told_on_the_last_try(self):
        puzzle = EmojiPuzzle.objects.create(emoji="🦁👑🧪", answer="The Lion King", alternatives="Lion King", level=SWEET, hint="A film")
        self.room("emoji", {"results": [{"key": f"e:{puzzle.pk}"}]})
        path = self.path(self.ask("emoji"))
        page = self.opened(path)
        self.assertNotContains(page, "The Lion King")
        wrong = self.client.post(f"{path}guess/", {"text": "Frozen"})
        self.assertEqual(wrong.json(), {"right": False})
        self.assertEqual(self.client.post(f"{path}guess/", {"text": "frozen", "last": "1"}).json(), {"right": False, "answer": "The Lion King"})
        self.assertEqual(self.client.post(f"{path}guess/", {"text": "lion king"}).json(), {"right": True, "answer": "The Lion King"})

    def test_an_emoji_puzzle_still_being_guessed_stays_in(self):
        puzzle = EmojiPuzzle.objects.create(emoji="🦁👑🧪", answer="The Lion King", level=SWEET)
        self.room("emoji", {"results": [], "current": {"key": f"e:{puzzle.pk}"}})
        self.assertNotContains(self.opened(self.path(self.ask("emoji"))), "🦁👑🧪")

    def test_guesses_are_limited(self):
        path = f"/q/{links.token('emoji', EmojiPuzzle.objects.create(emoji='🦁🧪', answer='Lion', level=SWEET).pk)}/guess/"
        codes = [self.client.post(path, {"text": "cat"}).status_code for _ in range(32)]
        self.assertEqual(codes[-1], 429)

    def test_who_knows_shares_a_question_never_a_saved_daily_answer(self):
        question = WhoKnowsQuestion.objects.filter(level=SWEET, active=True).first()
        self.room("who_knows", {"results": [{"key": f"w:{question.pk}"}, {"key": "s:99", "round": "daily"}], "current": None})
        page = self.opened(self.path(self.ask("who_knows")))
        self.assertContains(page, question.options[0])

    def test_same_wavelength_shares_the_prompt_and_the_score_only(self):
        cards = wavelength.for_couple(False)
        game = get_game("wavelength")
        state = game.start(cards, 1)
        state = game.apply(state, "start", actor_slot=1, cards=cards, payload={}, seed=3)
        first = state["prompts"][0]["text"]
        for slot, said in ((1, "ZebraAnn"), (2, "ZebraAnn")):
            state = game.apply(state, "answer", actor_slot=slot, cards=cards, payload={"prompt": 0, "text": said}, seed=3)
        state["seen"] = {"1": 1, "2": 1}
        self.room("wave", state)
        page = self.opened(self.path(self.ask("wave")))
        self.assertContains(page, first)
        self.assertContains(page, "1 of 1 so far")
        self.assertNotContains(page, "ZebraAnn")

    def drawing(self):
        state = {"drawings": {"1": [{"word": {"key": "d:DR-001", "text": "Sun", "also": []}, "strokes": STROKES}],
                              "2": [{"word": {"key": "d:DR-002", "text": "Moon", "also": []}, "strokes": STROKES[:1]}]}}
        self.room("draw", state)
        return self.ask("draw")

    def test_only_your_own_drawing_and_only_while_its_up(self):
        made = self.drawing()
        self.assertTrue(made.json()["drawing"])
        shared = SharedDrawing.objects.get()
        self.assertEqual((shared.author, shared.word, shared.strokes), (self.ann, "d:DR-001", STROKES))
        path = self.path(made)
        self.assertEqual(self.path(self.ask("draw")), path)  # Pressed twice: one link.
        self.assertContains(self.client.get(path), "Take it down")
        page = self.opened(path)
        self.assertNotContains(page, "Take it down")
        self.assertNotContains(page, "d:DR-001")
        self.assertEqual(self.client.get(f"{path}card.png")["Content-Type"], "image/png")
        self.assertEqual(self.client.post(f"{path}guess/", {"text": "sun"}).json(), {"right": True, "answer": "Sun"})
        self.client.force_login(self.ben)
        self.assertEqual(self.client.post(f"{path}down/").status_code, 404)
        self.client.force_login(self.ann)
        self.assertRedirects(self.client.post(f"{path}down/"), "/space/", fetch_redirect_response=False)
        self.assertEqual(self.opened(path).status_code, 404)

    def test_a_shared_drawing_goes_after_30_days_and_with_the_account(self):
        path = self.path(self.drawing())
        SharedDrawing.objects.update(created_at=timezone.now() - timedelta(days=30, minutes=1))
        self.assertContains(self.opened(path), "This one has gone", status_code=404)
        purge_due()
        self.assertFalse(SharedDrawing.objects.exists())
        self.client.force_login(self.ann)
        self.drawing()
        self.ann.delete()
        self.assertFalse(SharedDrawing.objects.exists())

    def test_drawings_are_in_the_download(self):
        from accounts.export import export_for
        SharedDrawing.objects.create(code="abc", author=self.ann, word="d:DR-001", strokes=STROKES)
        self.assertEqual(json.loads(json.dumps(export_for(self.ann), default=str))["shared_drawings"][0]["word"], "d:DR-001")

    def test_a_game_with_nothing_to_show_shares_its_own_picture(self):
        for mode in links.MODES:
            cache.clear()
            self.client.force_login(self.ann)
            made = self.ask(mode)
            page = self.opened(self.path(made))
            self.assertContains(page, f"social/{mode}")
        self.assertFalse(SharedDrawing.objects.exists())

    def test_only_the_two_of_you_can_make_one(self):
        _, (stranger, _) = make_couple("zcara@example.com", "zdan@example.com")
        self.client.force_login(stranger)
        self.assertEqual(self.ask("questions").status_code, 404)
        self.client.logout()
        self.assertIn(self.ask("questions").status_code, (302, 401, 403))

    def test_a_nudge_says_whose_game_never_who(self):
        made = self.ask("ayo", nudge="1").json()
        path = "/turn/" + made["url"].split("/turn/")[1]
        self.assertRedirects(self.client.get(path), f"/s/{self.couple.pk}/play/?mode=ayo", fetch_redirect_response=False)
        page = self.opened(path)
        self.assertContains(page, "your turn in Ayo")
        self.assertNotContains(page, "Zbenny")
        other = self.client.get(f"/turn/ayo/{uuid.uuid4()}/")  # A space that isn't there looks the same.
        self.assertEqual(other.status_code, 200)
        self.assertEqual(self.client.get(f"/turn/questions/{self.couple.pk}/").status_code, 404)
        self.client.force_login(self.ann)
        self.assertEqual(self.ask("questions", nudge="1").status_code, 400)

    def test_friends_can_share_too(self):
        type(self.couple).objects.filter(pk=self.couple.pk).update(kind=FRIENDS)
        self.card()
        self.assertContains(self.opened(self.path(self.ask("questions"))), "What made you smile today?")
