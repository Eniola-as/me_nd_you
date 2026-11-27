"""The comfort level on screen (owner, 2026-10-28 and 2026-11-26): each
partner sets their own on the couple space page; the mode menu and the play
page say "Playing at: Sweet" (never whose setting it is); Spicy Only's tile
is locked below Spicy with an explanation; a new custom question's level
defaults to the couple's. Also the logo plum in the browser bar, and
/favicon.ico for browsers that ask the site root."""

import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase

from accounts.consents import CONSENT_KINDS, record_consents
from couples import services as couples
from couples.for_tests import page_of
from couples.models import Membership
from game.levels import SPICY, SWEET
from play import comfort

LOCKED = "Spicy Only opens when you both choose Spicy."
PLAYING_AT = 'Playing at: <strong id="comfort-level">%s</strong>'


def make_couple(*emails):
    users = [get_user_model().objects.create_user(email=e, password="a-long-passphrase-1",
                                                  display_name=e.split("@")[0].title()) for e in emails]
    for user in users:
        record_consents(user, CONSENT_KINDS)
    couple = couples.create_couple(users[0])
    for user in users[1:]:
        couples.redeem_invitation(user, couples.create_invitation(users[0], couple))
    return couple, users


def client_for(user, **kwargs):
    client = Client(**kwargs)
    client.force_login(user)
    return client


class ScreenSetup(TestCase):
    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        patcher = mock.patch("play.modes.notify")
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_levels(self, ann, ben):
        Membership.objects.filter(user=self.ann).update(comfort=ann)
        Membership.objects.filter(user=self.ben).update(comfort=ben)

    @staticmethod
    def checked(html):
        return re.findall(r'<input[^>]*name="level"[^>]*value="(\w+)"[^>]*checked', html)


class SpacePageTests(ScreenSetup):
    def test_each_partner_sees_their_own_setting_and_the_couples_level(self):
        self.set_levels(SPICY, SWEET)
        # The setting is in Settings → Game.
        ann = client_for(self.ann).get(page_of(self.ann, "/settings/")).content.decode()
        ben = client_for(self.ben).get(page_of(self.ben, "/settings/")).content.decode()
        self.assertEqual(self.checked(ann), [SPICY])
        self.assertEqual(self.checked(ben), [SWEET])
        for html in (ann, ben):
            self.assertIn(PLAYING_AT % "Sweet", html)
            self.assertIn("You play at the lower of your two settings", html)

    def test_saving_a_setting_changes_it_through_the_level_service(self):
        with mock.patch("couples.views.comfort.set_level", wraps=comfort.set_level) as set_level:
            response = client_for(self.ann).post(f"/s/{self.couple.pk}/", {"action": "set_comfort", "level": SPICY})
        self.assertRedirects(response, f"/s/{self.couple.pk}/", fetch_redirect_response=False)
        set_level.assert_called_once_with(self.ann, self.couple, SPICY)
        self.assertEqual(Membership.objects.get(user=self.ann).comfort, SPICY)

    def test_an_unknown_level_changes_nothing(self):
        response = client_for(self.ann).post(f"/s/{self.couple.pk}/", {"action": "set_comfort", "level": "extreme"},
                                             follow=True)
        self.assertContains(response, "Choose Sweet or Spicy.")
        self.assertEqual(Membership.objects.get(user=self.ann).comfort, SWEET)

    def test_the_form_needs_the_csrf_token(self):
        response = client_for(self.ann, enforce_csrf_checks=True).post(
            f"/s/{self.couple.pk}/", {"action": "set_comfort", "level": SPICY})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Membership.objects.get(user=self.ann).comfort, SWEET)

    def test_someone_without_a_couple_sees_no_setting(self):
        loner = get_user_model().objects.create_user(email="cy@example.com", password="a-long-passphrase-1")
        record_consents(loner, CONSENT_KINDS)
        html = client_for(loner).get("/space/").content.decode()
        self.assertNotIn('name="level"', html)
        client_for(loner).post("/space/", {"action": "set_comfort", "level": SPICY})


class ModeMenuTests(ScreenSetup):
    def test_below_spicy_the_spicy_tile_is_locked_with_an_explanation(self):
        html = client_for(self.ann).get(page_of(self.ann, "/modes/")).content.decode()
        self.assertIn(PLAYING_AT % "Sweet", html)
        tile = re.search(r'<button[^>]*data-mode="spicy"[^>]*>', html).group(0)
        self.assertIn('aria-disabled="true"', tile)
        self.assertIn(LOCKED, html)

    def test_at_spicy_the_tile_is_open(self):
        self.set_levels(SPICY, SPICY)
        html = client_for(self.ann).get(page_of(self.ann, "/modes/")).content.decode()
        self.assertIn(PLAYING_AT % "Spicy", html)
        tile = re.search(r'<button[^>]*data-mode="spicy"[^>]*>', html).group(0)
        self.assertNotIn('aria-disabled="true"', tile)

    def test_the_mode_state_carries_the_level(self):
        state = client_for(self.ann).get(f"/api/s/{self.couple.pk}/mode/").json()
        self.assertEqual(state["level"], SWEET)
        self.set_levels(SPICY, SPICY)
        self.assertEqual(client_for(self.ben).get(f"/api/s/{self.couple.pk}/mode/").json()["level"], SPICY)


class PlayPageTests(ScreenSetup):
    def test_the_play_page_says_the_level_and_the_new_question_defaults_to_it(self):
        html = client_for(self.ann).get(page_of(self.ann, "/play/?mode=questions")).content.decode()
        self.assertIn(PLAYING_AT % "Sweet", html)
        self.assertEqual(re.findall(r'<input[^>]*name="new-level"[^>]*value="(\w+)"[^>]*checked', html), [SWEET])
        self.set_levels(SPICY, SPICY)
        html = client_for(self.ann).get(page_of(self.ann, "/play/?mode=questions")).content.decode()
        self.assertEqual(re.findall(r'<input[^>]*name="new-level"[^>]*value="(\w+)"[^>]*checked', html), [SPICY])


class BrowserBarTests(ScreenSetup):
    def test_pages_use_the_logo_plum_and_the_game_stays_dark(self):
        member = client_for(self.ann)
        for page in ["/", "/accounts/login/", "/privacy/", "/offline/", "/space/", "/modes/"]:
            with self.subTest(page):
                client = member if page in ("/space/", "/modes/") else Client()
                html = client.get(page, follow=True).content.decode()  # On to the space's own page.
                self.assertEqual(re.findall(r'name="theme-color" content="([^"]+)"', html), ["#25213D"])
        play = member.get(page_of(self.ann, "/play/?mode=questions")).content.decode()
        self.assertEqual(re.findall(r'name="theme-color" content="([^"]+)"', play), ["#111111"])

    def test_the_site_root_favicon_points_to_the_icon(self):
        response = Client().get("/favicon.ico")
        self.assertEqual(response.status_code, 302)
        self.assertRegex(response["Location"], r"^/static/icons/favicon(\.[0-9a-f]+)?\.ico$")
