"""Comfort levels in play (owner, 2026-10-28): the couple plays at the lower
of the two partners' levels, and the server never sends a card above it, in
any mode. Spicy Only needs Spicy. Custom questions without a level (from
before comfort levels, not reviewed yet) count as Spicy.

The bank is replaced by marked questions so each mode can be played to the
end and every view checked."""

import json
import uuid
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.consents import CONSENT_KINDS, record_consents
from couples import services as couples
from couples.models import Membership
from game.levels import SPICY, SWEET
from game.models import CustomQuestion, Question
from play import comfort, modes, services
from play.cards import DatabaseCards
from play.models import CoupleMode

LEAK = "SPICY-MARK"
QUESTION_MODES = [value for value, _ in Question.MODES if value != "mixed"]


def make_couple(*emails):
    users = [get_user_model().objects.create_user(email=e, password="a-long-passphrase-1") for e in emails]
    for user in users:
        record_consents(user, CONSENT_KINDS)
    couple = couples.create_couple(users[0])
    for user in users[1:]:
        couples.redeem_invitation(user, couples.create_invitation(users[0], couple))
    return couple, users


def set_comfort(couple, *levels_by_slot):
    for slot, level in enumerate(levels_by_slot, 1):
        Membership.objects.filter(couple=couple, slot=slot).update(comfort=level)


def marked_bank(couple):
    """Per mode: a Sweet and a Spicy bank question (a truth and a dare of
    each in Truth or Dare), and Sweet, Spicy and unreviewed custom ones."""
    Question.objects.all().delete()
    for mode in QUESTION_MODES:
        kinds = ["truth", "dare"] if mode == "truth" else [""]
        for kind in kinds:
            Question.objects.create(text=f"SWEET-MARK bank {mode} {kind}", mode=mode, kind=kind, level=SWEET)
            Question.objects.create(text=f"{LEAK} bank {mode} {kind}", mode=mode, kind=kind, level=SPICY)
            CustomQuestion.objects.create(space=couple, text=f"SWEET-MARK custom {mode} {kind}", mode=mode,
                                          kind=kind, level=SWEET)
            CustomQuestion.objects.create(space=couple, text=f"{LEAK} custom {mode} {kind}", mode=mode,
                                          kind=kind, level=SPICY)
            CustomQuestion.objects.create(space=couple, text=f"{LEAK} unreviewed {mode} {kind}", mode=mode,
                                          kind=kind, level=None)


def sweet_texts(mode):
    modes_ = QUESTION_MODES if mode == "mixed" else [mode]
    found = Question.objects.filter(mode__in=modes_, level=SWEET).values_list("text", flat=True)
    custom = CustomQuestion.objects.filter(mode__in=modes_, level=SWEET).values_list("text", flat=True)
    return {*found, *custom}


class Player:
    """Plays one room to the end as both partners, keeping every view."""

    def __init__(self, test, users, mode):
        self.test, self.users = test, users
        self.room = services.room_for(users[0], test.couple, modes.MODE_GAMES[mode], mode)
        self.seen = []

    def look(self):
        self.room.refresh_from_db()
        for user in self.users:
            self.seen.append(json.dumps(services.snapshot(self.room, user)))
        return services.snapshot(self.room, self.users[0])["state"]

    def act(self, user, action, **payload):
        self.room.refresh_from_db()
        services.apply_action(user, self.room.pk, action, self.room.version, str(uuid.uuid4()), payload)
        return self.look()

    def by_slot(self, slot):
        return self.users[slot - 1]

    def play(self):
        game = self.room.game
        state = self.look()
        for _ in range(60):
            if state["finished"]:
                break
            if game == "answer_reveal":
                card = state["current"]["key"]
                self.act(self.users[0], "answer", card=card, text="Mine")
                self.act(self.users[1], "answer", card=card, text="Yours")
                self.act(self.users[0], "react", card=card, target="partner", emoji="🔥")
                self.act(self.users[1], "seen", card=card)
                state = self.act(self.users[0], "next")
            elif game == "pick_reveal":
                card = state["current"]["key"]
                self.act(self.users[0], "pick", card=card, choice="a")
                self.act(self.users[1], "pick", card=card, choice="b")
                state = self.act(self.users[0], "next")
            elif game == "questions":
                state = self.act(self.users[1], "next")
            elif game == "mixed_turns":  # Each card its own mode's way.
                card, kind = state["current"]["key"], state["type"]
                mine, theirs = self.users if state["drawn_by_you"] else self.users[::-1]
                if kind == "question":
                    self.act(self.users[0], "answer", card=card, text="Mine")
                    self.act(self.users[1], "answer", card=card, text="Yours")
                elif kind == "would":
                    self.act(self.users[0], "pick", card=card, choice="a")
                    self.act(self.users[1], "pick", card=card, choice="b")
                elif kind == "truth":
                    self.act(mine, "respond", card=card, text="Said")
                else:
                    self.act(mine, "done", card=card)
                    self.act(theirs, "confirm", card=card, verdict="yes")
                state = self.act(self.users[1], "next")
            elif game == "truth_or_dare":
                turn = self.users[0] if state["your_turn"] else self.users[1]
                kind = "truth" if state["truths_left"] else "dare"
                state = self.act(turn, "choose", kind=kind)
                if not state["finished"] and state["truths_left"] + state["dares_left"]:
                    drawn = self.users[0] if state["drawn_by_you"] else self.users[1]
                    try:
                        state = self.act(drawn, "skip")
                    except services.Invalid:
                        pass  # The last of its kind.
            elif game == "challenge_turns":
                turn = self.users[0] if state["your_turn"] else self.users[1]
                state = self.act(turn, "draw")
                if not state["finished"]:
                    drawn = self.users[0] if state["drawn_by_you"] else self.users[1]
                    state = self.act(drawn, "skip")
        self.test.assertTrue(state["finished"], "the room never finished")
        self.act(self.users[0], "reset")
        return "\n".join(self.seen)


class ComfortSetup(TestCase):
    def setUp(self):
        self.couple, self.users = make_couple("ann@example.com", "ben@example.com")
        self.ann, self.ben = self.users
        marked_bank(self.couple)
        self.notify = mock.patch("play.modes.notify")
        self.notify.start()
        self.addCleanup(self.notify.stop)

    def start(self, mode):
        with self.captureOnCommitCallbacks(execute=True):
            modes.start(self.ann, self.couple, mode)


class CoupleLevelTests(ComfortSetup):
    def test_new_partners_play_sweet_until_both_pick_spicy(self):
        # Asked on day one (owner, 2026-12-24); before, everyone started at Spicy.
        self.assertEqual(comfort.couple_level(self.couple.pk), SWEET)
        self.assertEqual(comfort.set_level(self.ann, self.couple, SPICY), SWEET)
        self.assertEqual(comfort.set_level(self.ben, self.couple, SPICY), SPICY)

    def test_the_lower_setting_wins_whoever_holds_it(self):
        for levels_by_slot, expected in [((SPICY, SWEET), SWEET), ((SWEET, SPICY), SWEET),
                                         ((SPICY, SPICY), SPICY)]:
            set_comfort(self.couple, *levels_by_slot)
            self.assertEqual(comfort.couple_level(self.couple.pk), expected, levels_by_slot)


class SweetCoupleTests(ComfortSetup):
    """No card above Sweet in any mode, all the way through."""

    def setUp(self):
        super().setUp()
        set_comfort(self.couple, SWEET, SWEET)  # "Keep it sweet" on for both.

    def test_no_spicy_card_reaches_a_sweet_couple_in_any_mode(self):
        for mode in ["questions", "truth", "challenge", "would", "mixed"]:
            with self.subTest(mode=mode):
                self.start(mode)
                seen = Player(self, self.users, mode).play()
                self.assertNotIn(LEAK, seen)
                for text in sweet_texts(mode):  # And the test isn't vacuous.
                    shown = text.removeprefix("Truth: ").removeprefix("Dare: ")
                    self.assertIn(shown, seen)
                CoupleMode.objects.filter(couple=self.couple).delete()

    def test_the_database_source_refuses_a_spicy_card_by_key(self):
        spicy = Question.objects.get(text=f"{LEAK} bank questions ")
        unreviewed = CustomQuestion.objects.get(text=f"{LEAK} unreviewed questions ")
        cards = DatabaseCards(self.couple, "questions")
        self.assertIsNone(cards.get(f"q:{spicy.pk}"))
        self.assertIsNone(cards.get(f"c:{unreviewed.pk}"))
        self.assertNotIn(LEAK, json.dumps(cards.all()))

    def test_a_spicy_custom_question_does_not_join_open_games(self):
        self.start("questions")
        room = services.room_for(self.ann, self.couple, "answer_reveal", "questions")
        version = room.version
        for level in (SPICY, None):
            question = CustomQuestion.objects.create(space=self.couple, text=f"{LEAK} new {level}",
                                                     mode="questions", level=level)
            services.add_custom_card(question)
        room.refresh_from_db()
        self.assertEqual(room.version, version)
        sweet = CustomQuestion.objects.create(space=self.couple, text="Sweet new", mode="questions", level=SWEET)
        services.add_custom_card(sweet)
        room.refresh_from_db()
        self.assertIn(f"c:{sweet.pk}", room.state["deck"])

    def test_spicy_only_is_locked(self):
        with self.assertRaisesMessage(modes.Invalid, comfort.LOCKED_MODE_MESSAGE):
            modes.start(self.ann, self.couple, "spicy")
        with self.assertRaises(services.Locked):
            services.room_for(self.ann, self.couple, "answer_reveal", "spicy")
        self.start("questions")
        with self.assertRaisesMessage(modes.Invalid, comfort.LOCKED_MODE_MESSAGE):
            modes.request_switch(self.ann, self.couple, "spicy", self.couple.game_mode.version)

    def test_accepting_a_spicy_only_request_is_refused_below_spicy(self):
        set_comfort(self.couple, SPICY, SPICY)
        self.start("questions")
        modes.request_switch(self.ann, self.couple, "spicy", self.couple.game_mode.version)
        set_comfort(self.couple, SPICY, SWEET)  # Without the level-change service.
        self.couple.game_mode.refresh_from_db()
        with self.assertRaisesMessage(modes.Invalid, comfort.LOCKED_MODE_MESSAGE):
            modes.respond(self.ben, self.couple, True, self.couple.game_mode.version)

    def test_a_spicy_room_cannot_be_played_or_viewed_below_spicy(self):
        set_comfort(self.couple, SPICY, SPICY)
        self.start("spicy")
        room = services.room_for(self.ann, self.couple, "answer_reveal", "spicy")
        set_comfort(self.couple, SWEET, SPICY)  # Without the level-change service.
        for user in self.users:
            with self.assertRaises(services.Locked):
                services.snapshot(room, user)
            with self.assertRaises(services.Locked):
                services.apply_action(user, room.pk, "next", room.version, str(uuid.uuid4()))

    def test_pages_and_api_refuse_spicy_only(self):
        self.client.force_login(self.ann)
        space = f"/s/{self.couple.pk}/"
        self.assertRedirects(self.client.get(f"{space}play/?mode=spicy"), f"{space}modes/",
                             fetch_redirect_response=False)
        self.assertFalse(CoupleMode.objects.filter(couple=self.couple).exists())
        response = self.client.post(f"/api/s/{self.couple.pk}/mode/", {"action": "start", "mode": "spicy"},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 400)


class SpicyCoupleTests(ComfortSetup):
    def setUp(self):
        super().setUp()
        set_comfort(self.couple, SPICY, SPICY)

    def test_both_at_spicy_get_every_card_including_unreviewed_ones(self):
        for mode in ["questions", "spicy"]:
            with self.subTest(mode=mode):
                self.start(mode)
                seen = Player(self, self.users, mode).play()
                for prefix in ("bank", "custom", "unreviewed"):
                    self.assertIn(f"{LEAK} {prefix} {mode}", seen)
                CoupleMode.objects.filter(couple=self.couple).delete()


class CustomQuestionLevelTests(ComfortSetup):
    def post(self, **data):
        self.client.force_login(self.ann)
        return self.client.post(f"/api/s/{self.couple.pk}/custom-questions/", {"mode": "questions", **data},
                                content_type="application/json")

    def test_a_new_question_defaults_to_the_couples_level(self):
        # Spicy once both have picked it; Sweet while "Keep it sweet" is on.
        set_comfort(self.couple, SPICY, SPICY)
        self.assertEqual(self.post(text="One").status_code, 201)
        self.assertEqual(CustomQuestion.objects.get(text="One").level, SPICY)
        set_comfort(self.couple, SPICY, SWEET)
        self.post(text="Two")
        self.assertEqual(CustomQuestion.objects.get(text="Two").level, SWEET)

    def test_the_author_can_choose_a_level(self):
        self.assertEqual(self.post(text="Hot", level=SPICY).status_code, 201)
        self.assertEqual(CustomQuestion.objects.get(text="Hot").level, SPICY)

    def test_an_unknown_level_is_refused(self):
        self.assertEqual(self.post(text="Bad", level="extreme").status_code, 400)
        self.assertFalse(CustomQuestion.objects.filter(text="Bad").exists())
