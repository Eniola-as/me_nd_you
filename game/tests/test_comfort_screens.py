"""The comfort level on screen (owner, 2026-10-28, 2026-11-26 and
2026-11-28): each partner has their own "Keep it sweet" switch in Settings,
off here, where both have picked Spicy (FirstPickTests: before they have); if either has it on, both play Sweet. Only then do the mode
menu and the play page say "Playing at: Sweet" (never whose setting it is)
and is Spicy Only's tile locked, with an explanation; a new custom
question's level defaults to the couple's. Also the logo plum in the
browser bar, and /favicon.ico for browsers that ask the site root."""

import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase

from accounts.consents import CONSENT_KINDS, record_consents
from couples import services as couples
from couples.for_tests import both_pick, page_of
from couples.models import Membership
from game.levels import SPICY, SWEET
from play import comfort

LOCKED = "Spicy Only opens when neither of you has Keep it sweet on."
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
        both_pick(self.couple)
        patcher = mock.patch("play.modes.notify")
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_levels(self, ann, ben):
        Membership.objects.filter(user=self.ann).update(comfort=ann)
        Membership.objects.filter(user=self.ben).update(comfort=ben)

    @staticmethod
    def checked(html):
        return re.findall(r'<input[^>]*name="level"[^>]*value="(\w+)"[^>]*checked', html)


SHOWN = '<p class="comfort-line" id="comfort-line">Playing at:'
HIDDEN = '<p class="comfort-line" id="comfort-line" hidden>Playing at:'


class FirstPickTests(ScreenSetup):
    """Sweet or Spicy, asked once on day one (owner, 2026-12-24)."""

    ASKED = "How do you want to play?"

    def setUp(self):
        super().setUp()
        self.couple.memberships.update(comfort=SWEET, comfort_picked=False)
        self.here = f"/s/{self.couple.pk}/"

    def pick(self, user, level):
        return client_for(user).post(self.here, {"action": "set_comfort", "first": "1", "level": level}, follow=True)

    def test_each_is_asked_on_their_own_with_nothing_picked_for_them(self):
        html = client_for(self.ann).get(self.here).content.decode()
        form = html[html.index('id="first-pick"'):]
        form = form[:form.index("</form>")]
        self.assertIn(self.ASKED, form)
        self.assertEqual(form.count('type="radio"'), 2)
        self.assertNotIn("checked", form)
        self.pick(self.ann, SPICY)
        self.assertNotContains(client_for(self.ann).get(self.here), self.ASKED)
        self.assertContains(client_for(self.ben).get(self.here), self.ASKED)

    def test_the_answer_says_nothing_about_the_other(self):
        told = [self.pick(self.ann, SPICY).content.decode(), self.pick(self.ben, SPICY).content.decode()]
        for html in told:
            self.assertIn("Saved. You can change it any time in Settings.", html)
            self.assertNotIn("You&#x27;re playing at", html)
        self.assertEqual(comfort.couple_level(self.couple.pk), SPICY)

    def test_settings_counts_as_picking_and_the_menu_leads_back_to_the_question(self):
        self.assertContains(client_for(self.ann).get(f"{self.here}modes/"), "Pick Sweet or Spicy")
        client_for(self.ann).post(self.here, {"action": "set_comfort", "level": SWEET})
        self.assertNotContains(client_for(self.ann).get(self.here), self.ASKED)
        self.assertNotContains(client_for(self.ann).get(f"{self.here}modes/"), "Pick Sweet or Spicy")

    def test_friends_are_never_asked(self):
        type(self.couple).objects.filter(pk=self.couple.pk).update(kind="friends")
        self.assertNotContains(client_for(self.ann).get(self.here), self.ASKED)
        self.assertNotContains(client_for(self.ann).get(f"{self.here}modes/"), "Pick Sweet or Spicy")


class SpacePageTests(ScreenSetup):
    def test_one_keep_it_sweet_switch_each_off_by_default(self):
        html = client_for(self.ann).get(page_of(self.ann, "/settings/")).content.decode()  # Settings → Game.
        self.assertIn(">Keep it sweet<", html)
        self.assertIn("Hide adult content. If either of you turns this on, you both play sweet.", html)
        self.assertRegex(html, r'<input type="checkbox" role="switch" id="keep-sweet-switch" name="level" value="sweet"\s')
        self.assertEqual(self.checked(html), [])  # Off.
        # Unticked, the form still sends a level (Spicy), so the switch can be turned off.
        form = html[html.index('id="keep-sweet-form"'):html.index("</form>", html.index('id="keep-sweet-form"'))]
        self.assertLess(form.index('<input type="hidden" name="level" value="spicy" />'), form.index('role="switch"'))
        self.assertNotIn("How spicy?", html)
        self.assertNotIn('name="level" value="spicy" checked', html)  # No Sweet/Spicy radios any more.
        self.assertIn(HIDDEN, html)  # Everything allowed: no "Playing at" line.

    def test_each_partner_sees_their_own_switch_and_either_one_makes_both_sweet(self):
        self.set_levels(SPICY, SWEET)  # Ben turned it on.
        ann = client_for(self.ann).get(page_of(self.ann, "/settings/")).content.decode()
        ben = client_for(self.ben).get(page_of(self.ben, "/settings/")).content.decode()
        self.assertEqual(self.checked(ann), [])
        self.assertEqual(self.checked(ben), [SWEET])
        for html in (ann, ben):
            self.assertIn(SHOWN, html)
            self.assertIn(PLAYING_AT % "Sweet", html)
        self.assertEqual(comfort.couple_level(self.couple.pk), SWEET)

    def test_switching_on_and_off(self):
        here = f"/s/{self.couple.pk}/"
        on = client_for(self.ann).post(here, {"action": "set_comfort", "level": ["spicy", "sweet"],
                                              "next": f"{here}settings/"})
        self.assertRedirects(on, f"{here}settings/", fetch_redirect_response=False)
        self.assertEqual(Membership.objects.get(user=self.ann).comfort, SWEET)
        self.assertEqual(comfort.couple_level(self.couple.pk), SWEET)  # Either one is enough.
        client_for(self.ann).post(here, {"action": "set_comfort", "level": "spicy"})  # The switch off.
        self.assertEqual(Membership.objects.get(user=self.ann).comfort, SPICY)
        self.assertEqual(comfort.couple_level(self.couple.pk), SPICY)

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
        self.assertEqual(Membership.objects.get(user=self.ann).comfort, SPICY)

    def test_the_form_needs_the_csrf_token(self):
        response = client_for(self.ann, enforce_csrf_checks=True).post(
            f"/s/{self.couple.pk}/", {"action": "set_comfort", "level": SWEET})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Membership.objects.get(user=self.ann).comfort, SPICY)

    def test_someone_without_a_couple_sees_no_setting(self):
        loner = get_user_model().objects.create_user(email="cy@example.com", password="a-long-passphrase-1")
        record_consents(loner, CONSENT_KINDS)
        html = client_for(loner).get("/space/").content.decode()
        self.assertNotIn('name="level"', html)
        client_for(loner).post("/space/", {"action": "set_comfort", "level": SPICY})


class ModeMenuTests(ScreenSetup):
    def test_with_keep_it_sweet_on_the_spicy_tile_is_locked_with_an_explanation(self):
        self.set_levels(SWEET, SPICY)
        html = client_for(self.ann).get(page_of(self.ann, "/modes/")).content.decode()
        self.assertIn(SHOWN, html)
        self.assertIn(PLAYING_AT % "Sweet", html)
        tile = re.search(r'<button[^>]*data-mode="spicy"[^>]*>', html).group(0)
        self.assertIn('aria-disabled="true"', tile)
        self.assertIn(LOCKED, html)

    def test_by_default_the_tile_is_open_and_no_level_line_shows(self):
        html = client_for(self.ann).get(page_of(self.ann, "/modes/")).content.decode()
        self.assertIn(HIDDEN, html)
        tile = re.search(r'<button[^>]*data-mode="spicy"[^>]*>', html).group(0)
        self.assertNotIn('aria-disabled="true"', tile)

    def test_the_mode_state_carries_the_level(self):
        state = client_for(self.ann).get(f"/api/s/{self.couple.pk}/mode/").json()
        self.assertEqual(state["level"], SPICY)
        self.set_levels(SPICY, SWEET)
        self.assertEqual(client_for(self.ann).get(f"/api/s/{self.couple.pk}/mode/").json()["level"], SWEET)


class PlayPageTests(ScreenSetup):
    def test_the_level_line_only_while_sweet_and_a_new_question_defaults_to_the_level(self):
        html = client_for(self.ann).get(page_of(self.ann, "/play/?mode=questions")).content.decode()
        self.assertIn(HIDDEN, html)
        self.assertEqual(re.findall(r'<input[^>]*name="new-level"[^>]*value="(\w+)"[^>]*checked', html), [SPICY])
        self.set_levels(SWEET, SPICY)
        html = client_for(self.ann).get(page_of(self.ann, "/play/?mode=questions")).content.decode()
        self.assertIn(SHOWN, html)
        self.assertIn(PLAYING_AT % "Sweet", html)
        self.assertEqual(re.findall(r'<input[^>]*name="new-level"[^>]*value="(\w+)"[^>]*checked', html), [SWEET])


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
