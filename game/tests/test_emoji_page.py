"""Emoji Decoder, checkpoint 3: the menu tile, the play page and the live
race over the room socket. No answer is ever in a page; over the socket a
hint and guesses reach only their player, and the answer arrives only once
the puzzle is over."""

import importlib
import json
import uuid
from pathlib import Path
from unittest import mock

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.test import TestCase, TransactionTestCase, override_settings

import me_nd_you.asgi
from couples import services as couples
from couples.models import FRIENDS
from couples.test_space_isolation import couple_space, make_user, signed_in
from game.models import EmojiPuzzle
from play import modes

ORIGIN = b"https://me-nd-you.onrender.com"


@mock.patch("play.modes.notify")
class PageTests(TestCase):
    def setUp(self):
        self.ann, self.ben = make_user("ann@example.com"), make_user("ben@example.com")
        self.space = couple_space(self.ann, self.ben)
        self.client = signed_in(self.ann)

    def questions_page(self):
        """Questions' play page, in a space of its own (Ann's plays Emoji Decoder)."""
        cy, dee = make_user("cy@example.com"), make_user("dee@example.com")
        space = couple_space(cy, dee)
        response = signed_in(cy).get(f"/s/{space.pk}/play/?mode=questions")
        self.assertEqual((response.status_code, response.context["game"]), (200, "answer_reveal"))
        return response.content.decode()

    def test_the_menu_has_the_tile_in_couple_and_friends_spaces(self, _):
        self.assertIn('data-mode="emoji"', self.client.get(f"/s/{self.space.pk}/modes/").content.decode())
        friends = couples.create_space(self.ann, FRIENDS)
        self.assertIn('data-mode="emoji"', self.client.get(f"/s/{friends.pk}/modes/").content.decode())

    def test_the_tile_has_a_picture_like_the_others(self, _):
        """The "Pictures" menu (owner, 2026-12-24): two of the game's own emoji
        images and a question mark, hidden from screen readers, with no emoji
        characters (they'd look different on every phone)."""
        html = self.client.get(f"/s/{self.space.pk}/modes/").content.decode()
        tile = html[html.index('data-mode="emoji"'):]
        tile = tile[:tile.index("</button>")]
        self.assertRegex(tile, r'<svg class="art"[^>]*aria-hidden="true">')
        self.assertIn("emoji/noto/", tile)
        self.assertNotIn("mode-emoji", html)
        self.assertFalse(any(ord(char) > 0x2000 for char in tile), "the tile still has emoji characters")
        self.assertIn("Emoji Decoder", tile)

    def test_the_play_page_runs_the_race_and_holds_no_answer(self, _):
        html = self.client.get(f"/s/{self.space.pk}/play/?mode=emoji").content.decode()
        self.assertIn('data-game="emoji_decoder"', html)
        self.assertIn('id="emoji-panel"', html)
        self.assertIn("js/emoji-decoder.js", html)
        for part in ('id="emoji-choose"', 'value="race"', 'value="team"', 'id="emoji-timer"', 'id="emoji-reveal"',
                     'id="emoji-ready"', 'id="emojiAloneBtn"', 'id="emoji-end"', 'id="emoji-confirm"'):
            self.assertIn(part, html)
        self.assertIn('data-team="Your guess. Your partner sees it: you\'re a team."', html)
        self.assertIn(f"/ws/s/{self.space.pk}/room/", html)
        self.assertIn("Your guess. Your partner never sees it.", html)
        self.assertIn('body[data-game="emoji_decoder"] .front.emoji-face {', html)  # The emoji fill the card.
        # The page carries no puzzle at all: they come over the socket, answer-free.
        for puzzle in EmojiPuzzle.objects.all():
            with self.subTest(puzzle.emoji):
                if len(puzzle.answer) >= 6:  # Shorter ones ("Up") are ordinary page words.
                    self.assertNotIn(puzzle.answer, html)
                self.assertNotIn(puzzle.hint, html)
        self.assertEqual(modes.current_mode(self.ann, self.space), "emoji")

    def test_one_screen_for_each_job(self, _):
        """Owner, 2026-11-28: one main job per screen, with one main button."""
        from html import unescape

        html = unescape(self.client.get(f"/s/{self.space.pk}/play/?mode=emoji").content.decode())
        choose = html[html.index('id="emoji-choose"'):html.index('id="emoji-game"')]
        self.assertIn("How do you want to play?", choose)
        self.assertIn('value="race"', choose)
        self.assertIn('value="team"', choose)
        self.assertIn('id="emoji-picked"', choose)  # "Ben picked Team up", live.
        self.assertIn('id="emojiStartBtn" class="emoji-primary"', choose)
        self.assertIn(f'href="/s/{self.space.pk}/modes/"', choose)  # Back to games.
        self.assertNotIn("emoji-guess", choose)  # Nothing of the game on it.
        for screen in ("emoji-game", "emoji-reveal", "emoji-ready", "emoji-end"):
            self.assertIn(f'id="{screen}" class="emoji-screen"', html)
        for button in ("emojiGuessBtn", "emojiNextBtn", "emojiReadyBtn", "emojiEndBtn"):
            self.assertIn(f'id="{button}" class="emoji-primary"', html)  # One main button each.

    def test_how_to_play_has_the_owners_rules_for_each_style(self, _):
        from html import unescape

        html = unescape(self.client.get(f"/s/{self.space.pk}/play/?mode=emoji").content.decode())
        how = html[html.index('id="emoji-howto"'):]
        how = how[:how.index("</dialog>")]
        for line in ["You both get the same emoji. Type what it means before time runs out.",
                     "First right gets full points, second right gets half.",
                     '3 tries each. Hints cost points. "So close!" doesn\'t use a try.',
                     "The last puzzle of each round is worth double.",
                     "Solve each emoji together before time runs out.",
                     "Either of you can type. You share 5 tries and one hint.",
                     'Hints cost points. "So close!" doesn\'t use a try.',
                     "The last puzzle is worth double. Beat your best round!"]:
            self.assertIn(line, how)
        self.assertIn("Got it", how)
        self.assertIn("meyou-how-to-play-", (Path(settings.BASE_DIR) / "static" / "js" / "play-style-screens.js")
                      .read_text(encoding="utf-8"))  # Kept on this device only.

    def test_setup_lives_in_the_menu_not_on_the_game_screen(self, _):
        html = self.client.get(f"/s/{self.space.pk}/play/?mode=emoji").content.decode()
        menu = html[html.index('id="emoji-menu"'):]
        menu = menu[:menu.index("</dialog>")]
        for item in ("How to play", "Start over and change how you play", "Switch game"):
            self.assertIn(item, menu)
        game = html[html.index('id="emoji-game"'):html.index('id="emoji-reveal"')]
        for setup in ("Reset", "Switch Mode", "emoji-style"):
            self.assertNotIn(setup, game)
        self.assertIn('<dialog id="emoji-confirm"', html)  # Reset asks first, where it can't be missed.

    def test_only_emoji_decoders_page_hides_or_moves_anything(self, _):
        import re

        html = self.client.get(f"/s/{self.space.pk}/play/?mode=emoji").content.decode()
        # Every rule that hides the shared header, title, buttons or card is for a Race / Team up
        # game's page only: Emoji Decoder's, or Who Knows Who Best's (2026-12-12), never a shared one.
        style = "".join(re.findall(r"<style>(.*?)</style>", html, re.S))
        for rule in re.findall(r"([^{}]+)\{[^{}]*display:\s*none[^{}]*\}", style):
            for selector in rule.split(","):
                selector = selector.strip()
                if any(part in selector for part in ("#mode-title", ".buttons", "#flip-container", "#card-kind")):
                    self.assertTrue(selector.startswith(('body[data-game="emoji_decoder"]',
                                                         'body[data-game="who_knows"]')), selector)
        self.assertRegex(style, r'body\[data-game="emoji_decoder"\] \{\s*padding-bottom: 96px;')  # Room for chat.
        questions = self.questions_page()
        for shared in ("Let’s Play!", 'id="mode-title"', 'id="switchBtn"', 'id="resetBtn"', 'id="nextBtn"'):
            self.assertIn(shared, questions)

    def test_game_sounds_only_on_emoji_decoder_with_a_mute_button(self, _):
        html = self.client.get(f"/s/{self.space.pk}/play/?mode=emoji").content.decode()
        for script in ("js/sound/engine.js", "js/sound/play-style.js", "js/sound/emoji-decoder-set.js"):
            self.assertIn(script, html)
        self.assertIn('id="emojiSoundBtn"', html)
        self.assertIn("emojiCues.rebase()", html)  # A reconnect: nothing plays late.
        other = self.questions_page()
        self.assertNotIn('<script src="/static/js/sound/', other)  # No other mode gets sound.
        self.assertIn('<script src="/static/js/sound/engine.js"', html)

    def test_confetti_and_the_shake_only_on_emoji_decoder_and_never_with_reduced_motion(self, _):
        html = self.client.get(f"/s/{self.space.pk}/play/?mode=emoji").content.decode()
        self.assertIn("js/confetti.js", html)
        self.assertIn("@keyframes emoji-shake", html)
        self.assertIn("#emoji-guess.emoji-shake", html)
        self.assertIn(".emoji-flash", html)  # The highlight that stands in for both.
        # Reduced motion: the script flashes instead (tests/js/confetti.test.js); the page keeps
        # its one reduced-motion rule, the press effect's (game.tests.test_design).
        self.assertEqual(html.count("prefers-reduced-motion"), 1)
        self.assertIn("celebrationFor(cue.cue)", html)  # The play-style layer says when.
        self.assertIn("wrongGuess(emojiGuess", html)
        other = self.questions_page()
        self.assertNotIn('<script src="/static/js/confetti.js"', other)
        self.assertIn('<script src="/static/js/confetti.js"', html)

    def test_settings_has_the_game_sounds_switch_for_this_device(self, _):
        html = self.client.get(f"/s/{self.space.pk}/settings/").content.decode()
        self.assertIn('id="sounds-toggle"', html)
        self.assertIn("(this device)", html)
        self.assertIn("js/sound/engine.js", html)
        self.assertIn("meYouSound.setOn(storage, toggle.checked)", html)
        self.assertIn("silent switch", html)

    def test_now_playing_and_presence_know_the_name(self, _):
        modes.start(self.ann, self.space, "emoji")
        from django.utils.html import strip_tags

        html = " ".join(strip_tags(self.client.get(f"/s/{self.space.pk}/").content.decode()).split())
        self.assertIn("Now playing: Emoji Decoder", html)


@override_settings(ALLOWED_HOSTS=["me-nd-you.onrender.com"])
class SocketTests(TransactionTestCase):
    serialized_rollback = True

    def setUp(self):
        self.ann, self.ben = make_user("ann@example.com"), make_user("ben@example.com")
        self.space = couple_space(self.ann, self.ben)
        with mock.patch("play.modes.notify"):
            modes.start(self.ann, self.space, "emoji")
        from play.tests.test_emoji_decoder import both_present

        both_present(self, self.space, self.ann, self.ben)  # Their chat is connected too, as on the page.
        self.cookies = {}
        for user in (self.ann, self.ben):
            client = signed_in(user)
            self.cookies[user] = f"sessionid={client.cookies['sessionid'].value}".encode()

    def page(self, app, user):
        return WebsocketCommunicator(app, f"/ws/s/{self.space.pk}/room/emoji_decoder/emoji/",
                                     headers=[(b"origin", ORIGIN), (b"cookie", self.cookies[user])])

    @staticmethod
    async def frames(page):
        got = []
        while not await page.receive_nothing(timeout=0.7):
            got.append(await page.receive_json_from(timeout=1))
        return got

    @staticmethod
    def action(name, version, **payload):
        return {"type": "action", "action": name, "expectedVersion": version, "requestId": str(uuid.uuid4()),
                "payload": payload}

    def test_hints_guesses_and_the_answer_reach_only_whom_they_may(self):
        async def scenario(app):
            ann, ben = self.page(app, self.ann), self.page(app, self.ben)
            assert (await ann.connect())[0] and (await ben.connect())[0]
            choosing = (await self.frames(ann))[-1]
            await self.frames(ben)
            await ann.send_json_to(self.action("start", choosing["version"]))  # Race, the default.
            first = (await self.frames(ann))[-1]
            await self.frames(ben)
            key = first["state"]["current"]["key"]
            await ann.send_json_to(self.action("hint", first["version"], card=key))
            hinted = (await self.frames(ann))[-1]
            seen_by_ben = await self.frames(ben)
            await ann.send_json_to(self.action("guess", hinted["version"], card=key, text="a secret wrong guess"))
            guessed = (await self.frames(ann))[-1]
            seen_by_ben += await self.frames(ben)
            answer = await sync(lambda: EmojiPuzzle.objects.get(pk=key[2:]).answer)()
            hint = await sync(lambda: EmojiPuzzle.objects.get(pk=key[2:]).hint)()
            await ben.send_json_to(self.action("guess", guessed["version"], card=key, text=answer))
            solved = (await self.frames(ben))[-1]
            seen_by_ben.append(solved)
            seen_by_ann = await self.frames(ann)
            await ann.send_json_to(self.action("give_up", solved["version"], card=key))  # Race: Ann was still in.
            after = await self.frames(ann) + await self.frames(ben)
            await ann.disconnect(), await ben.disconnect()
            return first, hinted, seen_by_ben, seen_by_ann, after, answer, hint

        from channels.db import database_sync_to_async as sync

        first, hinted, seen_by_ben, seen_by_ann, after, answer, hint = async_to_sync(
            lambda: scenario(importlib.reload(me_nd_you.asgi).application))()
        self.assertNotIn(answer, json.dumps([first, hinted, *seen_by_ann]))  # Ann hasn't had it before the end.
        self.assertEqual(hinted["state"]["hint"], hint)
        self.assertNotIn(hint, json.dumps(seen_by_ben))  # Only Ann asked.
        self.assertNotIn("a secret wrong guess", json.dumps(seen_by_ben))
        self.assertEqual(seen_by_ben[-2]["state"]["partner"]["tries_left"], 2)
        self.assertTrue(seen_by_ann[-1]["state"]["partner"]["solved"])  # "Ben got it!", nothing more.
        self.assertIsNone(seen_by_ann[-1]["state"]["outcome"])
        outcomes = [frame["state"]["outcome"] for frame in after if frame.get("type") == "state"]
        self.assertTrue(outcomes and all(o and o["answer"] == answer for o in outcomes))
        self.assertEqual(sorted(o["solved"][0]["who"] for o in outcomes), ["partner", "you"])
