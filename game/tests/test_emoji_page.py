"""Emoji Decoder, checkpoint 3: the menu tile, the play page and the live
race over the room socket. No answer is ever in a page; over the socket a
hint and guesses reach only their player, and the answer arrives only once
the puzzle is over."""

import importlib
import json
import uuid
from unittest import mock

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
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

    def test_the_menu_has_the_tile_in_couple_and_friends_spaces(self, _):
        self.assertIn('data-mode="emoji"', self.client.get(f"/s/{self.space.pk}/modes/").content.decode())
        friends = couples.create_space(self.ann, FRIENDS)
        self.assertIn('data-mode="emoji"', self.client.get(f"/s/{friends.pk}/modes/").content.decode())

    def test_the_play_page_runs_the_race_and_holds_no_answer(self, _):
        html = self.client.get(f"/s/{self.space.pk}/play/?mode=emoji").content.decode()
        self.assertIn('data-game="emoji_decoder"', html)
        self.assertIn('id="emoji-panel"', html)
        self.assertIn("js/emoji-decoder.js", html)
        for part in ('id="emoji-start"', 'value="race"', 'value="team"', 'id="emoji-timer"', 'id="emoji-reveal"',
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

    def test_game_sounds_only_on_emoji_decoder_with_a_mute_button(self, _):
        html = self.client.get(f"/s/{self.space.pk}/play/?mode=emoji").content.decode()
        for script in ("js/sound/engine.js", "js/sound/play-style.js", "js/sound/emoji-decoder-set.js"):
            self.assertIn(script, html)
        self.assertIn('id="emojiSoundBtn"', html)
        self.assertIn("emojiCues.rebase()", html)  # A reconnect: nothing plays late.
        modes.start(self.ann, self.space, "questions")
        other = self.client.get(f"/s/{self.space.pk}/play/?mode=questions").content.decode()
        self.assertNotIn("js/sound/", other)  # No other mode gets sound.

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
