"""Explicit questions, only if both partners opt in (plan approved 3 Dec
2026, with the owner's additions; me_nd_you_review/EXPLICIT_OPT_IN_PLAN.md).

- One switch per person, per couple space, off by default. Friends spaces
  never have it.
- Explicit questions (bank rows with category "explicit") appear only when
  both active members have it on and the space plays at Spicy, in every
  mode and when a card is shown by its key.
- The other person never learns your setting: not on any page, API answer,
  socket message, notice, push, the admin, or in their data download.
- Nothing in the app ever nudges anyone to turn it on (owner, 3 Dec): no
  push, notice, card, banner or reminder. Spicy Only shows one neutral line
  while it's off, saying only where the setting is.
- Turning it off mid-game replaces an explicit card on screen; turning it
  on (both) mixes the explicit cards into the unplayed part."""

import json
import pathlib
import re
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from accounts.export import export_for
from couples import services as couples
from couples.models import FRIENDS, Membership
from game.levels import SPICY, SWEET
from game.models import Question
from notifications.models import Notification
from play import comfort, modes, services
from play.cards import DatabaseCards

from .test_comfort_enforcement import make_couple, set_comfort

MARK = "EXPLICIT-MARK"
LABEL = "Explicit questions — direct questions about sex, like positions and oral."
HELP = ("Off by default. They appear only if you both turn this on, and only while neither of you has Keep it "
        "sweet on. {partner} isn't told what you choose, but if you both turn it on, explicit questions will "
        "start appearing.")  # Owner's wording, 3 Dec 2026.


def explicit_bank():
    """A plain and an explicit Spicy question in Spicy Only and as truths,
    and a Sweet one in Questions."""
    Question.objects.all().delete()
    made = {}
    for mode, kind in (("spicy", ""), ("truth", "truth")):
        Question.objects.create(text=f"PLAIN spicy {mode}", mode=mode, kind=kind, level=SPICY)
        made[mode] = Question.objects.create(text=f"{MARK} {mode}", mode=mode, kind=kind, level=SPICY,
                                             category=comfort.EXPLICIT)
    Question.objects.create(text="PLAIN sweet questions", mode="questions", level=SWEET)
    return made


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


class Setup(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        set_comfort(self.couple, SPICY, SPICY)
        self.explicit = explicit_bank()
        self.space = f"/s/{self.couple.pk}/"

    def opt(self, user, on):
        with self.captureOnCommitCallbacks(execute=True):
            comfort.set_explicit(user, self.couple, on)

    def texts(self, mode):
        return [card["text"] for card in DatabaseCards(self.couple, mode).all()]


class SwitchTests(Setup):
    def test_off_by_default(self):
        self.assertEqual(list(Membership.objects.filter(couple=self.couple).values_list("explicit_ok", flat=True)),
                         [False, False])

    def test_each_switch_changes_only_its_own(self):
        self.opt(self.ann, True)
        self.assertTrue(Membership.objects.get(couple=self.couple, user=self.ann).explicit_ok)
        self.assertFalse(Membership.objects.get(couple=self.couple, user=self.ben).explicit_ok)
        self.opt(self.ann, False)
        self.assertFalse(Membership.objects.get(couple=self.couple, user=self.ann).explicit_ok)

    def test_friends_spaces_never_have_it(self):
        friends = couples.create_space(self.ann, FRIENDS)
        with self.assertRaises(comfort.LevelError):
            comfort.set_explicit(self.ann, friends, True)
        page = client_for(self.ann).get(f"/s/{friends.pk}/settings/").content.decode()
        self.assertNotIn("explicit", page.lower())
        exported = {space["kind"]: space for space in export_for(self.ann)["spaces"]}
        self.assertNotIn("your_explicit_questions_choice", exported["friends"])
        self.assertIn("your_explicit_questions_choice", exported["couple"])

    def test_the_switch_in_settings_with_its_label(self):
        page = client_for(self.ann).get(f"{self.space}settings/").content.decode()
        self.assertIn(LABEL, page)
        self.assertIn(HELP.format(partner="Your partner"), " ".join(page.split()).replace("&#x27;", "'"))
        self.assertIn('id="explicit-switch"', page)
        self.assertNotIn('id="explicit-switch" name="explicit" value="on" checked', page)  # Off by default.

    def test_flipping_it_from_settings(self):
        client = client_for(self.ann)
        response = client.post(self.space, {"action": "set_explicit", "explicit": "on",
                                            "next": f"{self.space}settings/"}, follow=True)
        self.assertContains(response, "Saved.")
        self.assertTrue(Membership.objects.get(couple=self.couple, user=self.ann).explicit_ok)
        client.post(self.space, {"action": "set_explicit", "explicit": "off"})
        self.assertFalse(Membership.objects.get(couple=self.couple, user=self.ann).explicit_ok)


class WhenTheyAppearTests(Setup):
    def test_never_while_either_is_off(self):
        for ann, ben in ((False, False), (True, False), (False, True)):
            Membership.objects.filter(couple=self.couple, user=self.ann).update(explicit_ok=ann)
            Membership.objects.filter(couple=self.couple, user=self.ben).update(explicit_ok=ben)
            for mode in ("spicy", "truth", "mixed"):
                self.assertFalse([t for t in self.texts(mode) if MARK in t], (ann, ben, mode))
                self.assertIn(f"PLAIN spicy {'truth' if mode == 'truth' else 'spicy'}", self.texts(mode))
            for question in self.explicit.values():
                self.assertIsNone(DatabaseCards(self.couple, question.mode).get(f"q:{question.pk}"))

    def test_when_both_are_on_in_every_mode_and_by_key(self):
        self.opt(self.ann, True)
        self.opt(self.ben, True)
        self.assertIn(f"{MARK} spicy", self.texts("spicy"))
        self.assertIn(f"{MARK} truth", self.texts("truth"))
        self.assertTrue({f"{MARK} spicy", f"{MARK} truth"} <= set(self.texts("mixed")))
        for question in self.explicit.values():
            self.assertIsNotNone(DatabaseCards(self.couple, question.mode).get(f"q:{question.pk}"))

    def test_never_while_either_keeps_it_sweet(self):
        self.opt(self.ann, True)
        self.opt(self.ben, True)
        set_comfort(self.couple, SPICY, SWEET)
        for mode in ("truth", "mixed"):
            self.assertFalse([t for t in self.texts(mode) if MARK in t])

    def test_never_in_a_friends_space(self):
        cat = get_user_model().objects.create_user(email="cat@example.com", password="a-long-passphrase-1")
        friends = couples.create_space(self.ann, FRIENDS)
        couples.redeem_invitation(cat, couples.create_invitation(self.ann, friends))
        Membership.objects.filter(couple=friends).update(explicit_ok=True)  # Even if it were ever set.
        for mode in ("truth", "mixed"):
            self.assertFalse([c for c in DatabaseCards(friends, mode).all() if MARK in c["text"]])


class PrivateTests(Setup):
    """The other person never learns your setting."""

    def setUp(self):
        super().setUp()
        with self.captureOnCommitCallbacks(execute=True):
            modes.start(self.ann, self.couple, "spicy")

    @staticmethod
    def _same_every_time(html):
        """Without what changes on every request (the CSRF token and the
        Content-Security-Policy nonce)."""
        return re.sub(r'(csrfmiddlewaretoken" value|data-csrf|nonce)="[^"]+"', "", html)

    def ben_sees(self):
        client = client_for(self.ben)
        pages = {path: self._same_every_time(client.get(path).content.decode()) for path in (
            self.space, f"{self.space}modes/", f"{self.space}play/?mode=spicy", f"{self.space}daily/",
            f"{self.space}answers/", "/spaces/")}
        settings_page = self._same_every_time(client.get(f"{self.space}settings/").content.decode())
        start = settings_page.index('<section id="settings-game">')
        pages["settings"] = settings_page[start:settings_page.index("</section>", start)]
        room = services.room_for(self.ben, self.couple, "answer_reveal", "spicy")
        # Sorted keys: PostgreSQL keeps a stored state's keys in its own order,
        # which tells nothing (seen in the checkpoint 4 PostgreSQL run).
        pages["room"] = json.dumps({k: v for k, v in services.snapshot(room, self.ben).items() if k != "version"},
                                   sort_keys=True)
        pages["mode"] = json.dumps(modes.snapshot(self.couple, self.ben), sort_keys=True)
        pages["export"] = json.dumps(export_for(self.ben), default=str)
        return pages

    def test_nothing_ben_sees_changes_when_ann_turns_it_on(self):
        before = self.ben_sees()
        self.opt(self.ann, True)
        after = self.ben_sees()
        for name in before:
            if name == "export":
                continue  # Dates move; checked below.
            self.assertEqual(before[name], after[name], name)
        self.assertNotIn("true", json.dumps({k: v for k, v in json.loads(after["export"]).items()
                                            if "explicit" in k}))

    def test_your_download_has_your_choice_only(self):
        self.opt(self.ann, True)
        ann_space = export_for(self.ann)["spaces"][0]
        ben_space = export_for(self.ben)["spaces"][0]
        self.assertIs(ann_space["your_explicit_questions_choice"], True)
        self.assertIs(ben_space["your_explicit_questions_choice"], False)
        self.assertEqual([k for k in json.dumps(ben_space).split('"') if "explicit" in k],
                         ["your_explicit_questions_choice"])

    def test_not_in_the_admin(self):
        admin = get_user_model().objects.create_superuser(email="admin@example.com", password="a-long-passphrase-1")
        page = client_for(admin).get(f"/{settings.ADMIN_URL}couples/couple/{self.couple.pk}/change/")
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("explicit", page.content.decode().lower())


class NoNudgeTests(Setup):
    """Owner, 3 Dec 2026: nothing in the app ever nudges anyone to turn it
    on; the neutral line in Spicy Only only says where the setting is."""

    def test_switching_sends_nothing_to_anyone(self):
        with mock.patch("notifications.push.send_text") as push, mock.patch("play.modes.notify") as page_event:
            for user, on in ((self.ann, True), (self.ben, True), (self.ben, False), (self.ann, False)):
                self.opt(user, on)
        push.assert_not_called()
        page_event.assert_not_called()
        self.assertFalse(Notification.objects.exists())

    def test_no_page_mentions_it_but_settings_and_spicy_only(self):
        for user in (self.ann, self.ben):
            client = client_for(user)
            for path in (self.space, f"{self.space}modes/", f"{self.space}play/?mode=questions",
                         f"{self.space}daily/", f"{self.space}answers/", "/spaces/", "/"):
                html = client.get(path, follow=True).content.decode().lower()
                self.assertNotIn("explicit", html, path)

    def test_the_spicy_only_line_says_only_where_the_setting_is(self):
        with self.captureOnCommitCallbacks(execute=True):
            modes.start(self.ann, self.couple, "spicy")
        html = client_for(self.ben).get(f"{self.space}play/?mode=spicy").content.decode()
        lines = re.findall(r"<p[^>]*id=\"setting-line\"[^>]*>(.*?)</p>", html, re.S)
        self.assertEqual(lines, [comfort.EXPLICIT_OFF_LINE])
        self.assertNotIn("<a", lines[0])
        self.assertNotIn("<button", lines[0])
        self.assertEqual(html.lower().count("explicit"), 1)  # The line only.

    def test_no_code_that_sends_or_shows_anything_mentions_it(self):
        root = pathlib.Path(settings.BASE_DIR)
        sources = [*root.joinpath("notifications").rglob("*.py"), *root.joinpath("notifications").rglob("*.html"),
                   *root.joinpath("static", "js").rglob("*.js"), root / "play" / "daily_push.py",
                   *root.joinpath("game", "templates").rglob("*.html"),
                   *root.joinpath("couples", "templates").rglob("*.html")]
        for path in sources:
            if "tests" in path.parts:
                continue
            self.assertNotIn("explicit", path.read_text(encoding="utf-8").lower(), path)


class SpicyOnlyLineTests(Setup):
    def page(self, user):
        return client_for(user).get(f"{self.space}play/?mode=spicy").content.decode()

    def test_shown_to_both_while_it_is_off_for_the_space(self):
        with self.captureOnCommitCallbacks(execute=True):
            modes.start(self.ann, self.couple, "spicy")
        self.opt(self.ann, True)  # Only one of them: still off for the space.
        for user in (self.ann, self.ben):
            self.assertIn(comfort.EXPLICIT_OFF_LINE, self.page(user))

    def test_not_shown_when_both_are_on(self):
        with self.captureOnCommitCallbacks(execute=True):
            modes.start(self.ann, self.couple, "spicy")
        self.opt(self.ann, True)
        self.opt(self.ben, True)
        for user in (self.ann, self.ben):
            self.assertNotIn(comfort.EXPLICIT_OFF_LINE, self.page(user))
            self.assertNotIn('id="setting-line"', self.page(user))

    def test_not_on_other_modes(self):
        with self.captureOnCommitCallbacks(execute=True):
            modes.start(self.ann, self.couple, "questions")
        self.assertNotIn(comfort.EXPLICIT_OFF_LINE, client_for(self.ann).get(
            f"{self.space}play/?mode=questions").content.decode())


class MidGameTests(Setup):
    def room(self):
        with self.captureOnCommitCallbacks(execute=True):
            modes.start(self.ann, self.couple, "spicy")
        return services.room_for(self.ann, self.couple, "answer_reveal", "spicy")

    def keys(self, room):
        room.refresh_from_db()
        return set(room.state["deck"]), (room.state.get("current") or {}).get("key")

    def test_turning_it_on_mixes_them_into_the_unplayed_part(self):
        room = self.room()
        explicit_key = f"q:{self.explicit['spicy'].pk}"
        self.assertNotIn(explicit_key, self.keys(room)[0])
        with mock.patch("play.services.notify_room"):
            self.opt(self.ann, True)
            self.assertNotIn(explicit_key, self.keys(room)[0])  # One isn't enough.
            self.opt(self.ben, True)
        self.assertIn(explicit_key, self.keys(room)[0])

    def test_turning_it_off_replaces_one_on_screen(self):
        self.opt(self.ann, True)
        self.opt(self.ben, True)
        room = self.room()
        explicit_key = f"q:{self.explicit['spicy'].pk}"
        for _ in range(5):
            if self.keys(room)[1] == explicit_key:
                break
            with self.captureOnCommitCallbacks(execute=True):
                room.refresh_from_db()
                services.apply_action(self.ann, room.pk, "next", room.version, None)
        self.assertEqual(self.keys(room)[1], explicit_key)
        with mock.patch("play.services.notify_room"):
            self.opt(self.ben, False)
        deck, current = self.keys(room)
        self.assertNotEqual(current, explicit_key)
        self.assertNotIn(explicit_key, deck)
        self.assertNotIn(MARK, json.dumps(services.snapshot(room, self.ann)))


class EmergencyOffSwitchTests(Setup):
    """EXPLICIT_QUESTIONS_OFF (owner, 2026-12-04): set in Render's environment,
    it hides every explicit question everywhere at once, whatever anyone's
    switch says, without a rollback. The first thing to use if anything
    looks wrong. Not set by default."""

    def both_on_with_one_on_screen(self):
        self.opt(self.ann, True)
        self.opt(self.ben, True)
        with self.captureOnCommitCallbacks(execute=True):
            modes.start(self.ann, self.couple, "spicy")
        room = services.room_for(self.ann, self.couple, "answer_reveal", "spicy")
        explicit_key = f"q:{self.explicit['spicy'].pk}"
        for _ in range(5):
            room.refresh_from_db()
            if (room.state.get("current") or {}).get("key") == explicit_key:
                return room
            with self.captureOnCommitCallbacks(execute=True):
                services.apply_action(self.ann, room.pk, "next", room.version, None)
        self.fail("no explicit card came up")

    def test_off_by_default(self):
        self.assertFalse(settings.EXPLICIT_QUESTIONS_OFF)

    def test_hides_them_everywhere_even_when_both_are_on(self):
        self.opt(self.ann, True)
        self.opt(self.ben, True)
        with self.settings(EXPLICIT_QUESTIONS_OFF=True):
            self.assertFalse(comfort.explicit_on(self.couple.pk))
            for mode in ("spicy", "truth", "mixed"):
                self.assertFalse([t for t in self.texts(mode) if MARK in t], mode)
            for question in self.explicit.values():
                self.assertIsNone(DatabaseCards(self.couple, question.mode).get(f"q:{question.pk}"))

    def test_a_game_in_progress_drops_them_when_next_opened(self):
        room = self.both_on_with_one_on_screen()
        with self.settings(EXPLICIT_QUESTIONS_OFF=True), mock.patch("play.services.notify_room"):
            for user in (self.ann, self.ben):
                shown = json.dumps(services.snapshot(room, user))
                self.assertNotIn(MARK, shown)
                self.assertNotIn("This question was removed", shown)
            room.refresh_from_db()
            self.assertNotIn(f"q:{self.explicit['spicy'].pk}", json.dumps(room.state))
            for _ in range(4):  # Playing on never brings one back, or a gap, to the deck's end.
                room.refresh_from_db()
                try:
                    with self.captureOnCommitCallbacks(execute=True):
                        services.apply_action(self.ann, room.pk, "next", room.version, None)
                except services.Invalid:
                    break  # This small test bank has run out of cards.
                shown = json.dumps(services.snapshot(room, self.ann))
                self.assertNotIn(MARK, shown)
                self.assertNotIn("This question was removed", shown)

    def test_playing_first_also_drops_them(self):
        room = self.both_on_with_one_on_screen()
        with self.settings(EXPLICIT_QUESTIONS_OFF=True), mock.patch("play.services.notify_room"):
            room.refresh_from_db()
            with self.assertRaises(services.Stale):  # The game moved under the page: it reloads.
                services.apply_action(self.ann, room.pk, "next", room.version, None)
            room.refresh_from_db()
            self.assertNotIn(f"q:{self.explicit['spicy'].pk}", json.dumps(room.state))

    def test_turning_it_back_off_restores_the_switches(self):
        self.opt(self.ann, True)
        self.opt(self.ben, True)
        with self.settings(EXPLICIT_QUESTIONS_OFF=True):
            self.assertFalse(comfort.explicit_on(self.couple.pk))
        self.assertTrue(comfort.explicit_on(self.couple.pk))


class DropFromGamesCommandTests(EmergencyOffSwitchTests.__base__):
    """manage.py drop_explicit_from_games (owner, 2026-12-04): the first step
    of the emergency rollback, run from the owner's PC before undoing game
    0022. A game keeps the text of the card on screen, so undoing the rows
    alone would leave an explicit card showing (and gaps in the deck) after
    the code rollback. Works whether or not the off switch is set."""

    def test_every_open_game_drops_them_without_the_off_switch(self):
        from io import StringIO

        from django.core.management import call_command

        room = EmergencyOffSwitchTests.both_on_with_one_on_screen(self)
        out = StringIO()
        with mock.patch("play.services.notify_room"):
            call_command("drop_explicit_from_games", stdout=out)
        room.refresh_from_db()
        self.assertNotIn(MARK, json.dumps(room.state))
        for question in self.explicit.values():
            self.assertNotIn(f"q:{question.pk}", json.dumps(room.state))
        self.assertIn("Explicit questions dropped from 1 game(s)", out.getvalue())
        out = StringIO()
        call_command("drop_explicit_from_games", stdout=out)  # Again: nothing left to do.
        self.assertIn("from 0 game(s)", out.getvalue())
