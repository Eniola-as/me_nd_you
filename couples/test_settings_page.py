"""The Settings page (owner, 2026-11-27). /settings/ gathers what crowded
the space page and the old profile page:
- Game: How spicy?, Save our answers, custom questions to review
- Notifications: this device on or off
- Account: your name, sign out
- Privacy & data: your consents, Download my data, the privacy notice
- Danger zone: leave the couple space, delete my account
The space page keeps both names with online status, Play together, a bell
with the unread count that folds open the notifications, a Settings link
and "How Me & You works". Every old link and form keeps working."""

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from accounts.consents import CONSENT_KINDS, record_consents
from chat.tests import make_couple
from couples import services as couples
from couples.for_tests import both_pick
from couples.models import Membership
from game.models import CustomQuestion
from notifications import services as notifications

PASSWORD = "a-long-passphrase-1"


def client_for(user, **kwargs):
    client = Client(**kwargs)
    client.force_login(user)
    return client


class Setup(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        for user in (self.ann, self.ben):
            record_consents(user, CONSENT_KINDS)
        self.ann_client = client_for(self.ann)
        self.here = f"/s/{self.couple.pk}/"  # Ann's space.

    def page(self, path="/settings/", client=None):
        """The page, following old addresses on to the space's own."""
        return " ".join((client or self.ann_client).get(path, follow=True).content.decode().split())


class SettingsPageTests(Setup):
    def test_signed_out_people_sign_in_first(self):
        response = Client().get("/settings/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_the_five_sections_in_order(self):
        html = self.page()
        positions = [html.index(f'id="{section}"') for section in
                     ("settings-game", "settings-notifications", "settings-account", "settings-privacy",
                      "settings-danger")]
        self.assertEqual(positions, sorted(positions))
        for heading in (">What you two play<", ">What you keep<", ">Reminders<", ">You<", ">Privacy &amp; data<",
                        ">Leaving<"):
            self.assertIn(heading, html)

    def test_game_settings(self):
        CustomQuestion.objects.create(space=self.couple, text="Unreviewed one?", mode="questions", author=self.ann)
        html = self.page()
        self.assertIn('name="level" value="sweet"', html)
        self.assertIn('value="set_comfort"', html)
        self.assertIn('id="save-answers"', html)
        self.assertIn('value="save_answers_on"', html)
        self.assertIn(f'href="{self.here}answers/"', html)
        self.assertIn('id="review"', html)
        self.assertIn("Unreviewed one?", html)
        self.assertIn(f'action="{self.here}"', html)  # The forms go to this space's page,
        self.assertIn(f'name="next" value="{self.here}settings/"', html)  # and come back here.

    def test_notifications_account_privacy_and_danger_zone(self):
        html = self.page()
        self.assertIn('id="push-settings"', html)
        self.assertIn("js/push-toggle.js", html)
        self.assertIn('action="/accounts/profile/"', html)  # Your name.
        self.assertIn('action="/accounts/logout/"', html)
        self.assertIn('action="/accounts/profile/download/"', html)
        self.assertIn('id="download"', html)
        self.assertIn('href="/privacy/"', html)
        self.assertIn("Your consents", html)
        self.assertIn('value="leave_couple"', html)
        self.assertIn('action="/accounts/profile/delete/"', html)
        self.assertIn('id="delete"', html)

    def test_without_a_couple_only_what_applies(self):
        solo = get_user_model().objects.create_user(email="solo@example.com", password=PASSWORD)
        record_consents(solo, CONSENT_KINDS)
        html = self.page(client=client_for(solo))
        self.assertNotIn('value="set_comfort"', html)
        self.assertNotIn('value="leave_couple"', html)
        self.assertIn('action="/accounts/profile/delete/"', html)
        self.assertIn('action="/accounts/profile/"', html)


class ActionsComeBackTests(Setup):
    def test_space_actions_from_settings_come_back_to_settings(self):
        response = self.ann_client.post(self.here, {"action": "set_comfort", "level": "sweet",
                                                    "next": f"{self.here}settings/"})
        self.assertRedirects(response, f"{self.here}settings/", fetch_redirect_response=False)
        self.assertEqual(Membership.objects.get(user=self.ann).comfort, "sweet")

    def test_only_settings_is_a_place_to_come_back_to(self):
        for unsafe in ("https://evil.example/", "//evil.example/", "/accounts/logout/", "/settings/"):
            response = self.ann_client.post(self.here, {"action": "save_answers_on", "next": unsafe})
            self.assertRedirects(response, self.here, fetch_redirect_response=False)

    def test_the_old_profile_page_redirects_to_settings(self):
        self.assertRedirects(self.ann_client.get("/accounts/profile/"), "/settings/", fetch_redirect_response=False)

    def test_changing_your_name_comes_back_to_settings(self):
        response = self.ann_client.post("/accounts/profile/", {"display_name": "Annie"})
        self.assertRedirects(response, "/settings/", fetch_redirect_response=False)
        self.ann.refresh_from_db()
        self.assertEqual(self.ann.display_name, "Annie")

    def test_a_bad_name_shows_its_error_on_settings(self):
        response = self.ann_client.post("/accounts/profile/", {"display_name": "x" * 200})
        self.assertEqual(response.status_code, 200)
        self.assertIn('id="settings-account"', response.content.decode())

    def test_a_wrong_download_password_shows_its_error_on_settings(self):
        self.ann.set_password(PASSWORD)
        self.ann.save()
        client = client_for(self.ann)
        html = client.post("/accounts/profile/download/", {"password": "wrong"}).content.decode()
        self.assertIn('id="settings-privacy"', html)
        self.assertIn('role="alert"', html)

    def test_deleting_without_the_box_shows_its_error_on_settings_with_the_section_open(self):
        html = self.ann_client.post("/accounts/profile/delete/", {"password": PASSWORD}).content.decode()
        self.assertIn('id="settings-danger"', html)
        self.assertIn('<details id="delete" open>', html)


class SpacePageTests(Setup):
    def test_the_space_page_keeps_only_the_essentials(self):
        both_pick(self.couple)  # Until then it asks Sweet or Spicy, once.
        html = self.page("/space/")
        for kept in (f'href="{self.here}us/"', 'id="notifications-bell"', 'data-mode="ayo"', 'data-mode="spicy"',
                     'id="partner-status"', "Ben"):
            self.assertIn(kept, html)
        for on_us in (f'href="{self.here}moments/"', 'value="thought"', 'id="tour-replay"'):
            self.assertNotIn(on_us, html)  # Games only.
        for moved in ('value="set_comfort"', 'value="save_answers_on"', 'value="leave_couple"', 'id="push-settings"',
                      'action="/accounts/logout/"'):
            self.assertNotIn(moved, html)
        # The chat connection fills in the partner's status ("Online", "Last seen …").
        self.assertIn('getElementById("partner-status")', html)

    def test_us_has_everything_that_is_not_a_game(self):
        both_pick(self.couple)
        html = self.page(f"{self.here}us/")
        for part in (f'href="{self.here}moments/"', f'href="{self.here}topics/"', f'href="{self.here}settings/"',
                     f'href="{self.here}daily/"', 'href="/spaces/"', 'value="thought"', 'id="tour-replay"',
                     'id="notifications-bell"', "Your tree."):
            self.assertIn(part, html)
        self.assertNotIn('class="mode-card', html)

    def test_a_form_on_us_comes_back_to_us(self):
        response = self.ann_client.post(f"{self.here}us/", {"action": "thought"})
        self.assertRedirects(response, f"{self.here}us/", fetch_redirect_response=False)

    def test_the_us_tab_says_when_something_there_wants_a_look(self):
        for user in (self.ann, self.ben):
            user.display_name = "Somebody"
            user.save()
        news = "something to see"
        self.assertNotIn(news, self.page("/space/"))
        CustomQuestion.objects.create(space=self.couple, text="Old one?", mode="questions", author=self.ann)
        Membership.objects.filter(user=self.ann).update(comfort="sweet")
        self.assertIn(news, self.page("/space/"))

    def test_the_bell_shows_the_unread_count_and_folds_open_the_list(self):
        notifications.notify(self.ann.pk, self.couple.pk, notifications.CHAT)
        html = self.page("/space/")
        self.assertIn('<details id="notifications-bell"', html)
        self.assertIn("Notifications, 1 new", html)
        self.assertIn("Ben sent you a message", html)
        self.assertIn('action="/notifications/', html)

    def test_the_review_banner_points_to_settings(self):
        CustomQuestion.objects.create(space=self.couple, text="Old one?", mode="questions", author=self.ann)
        Membership.objects.filter(user=self.ann).update(comfort="sweet")  # Shown only while "Keep it sweet" is on.
        html = self.page(f"{self.here}us/")
        self.assertIn("You have 1 custom question to review", html)
        self.assertIn(f'href="{self.here}settings/#review"', html)

    def test_someone_without_a_partner_can_still_invite(self):
        solo = get_user_model().objects.create_user(email="solo@example.com", password=PASSWORD)
        record_consents(solo, CONSENT_KINDS)
        solo_space = couples.create_couple(solo)
        html = self.page("/space/", client=client_for(solo))
        self.assertIn('value="create_invite"', html)
        html = self.page(f"/s/{solo_space.pk}/us/", client=client_for(solo))
        self.assertIn(f'href="/s/{solo_space.pk}/settings/"', html)
