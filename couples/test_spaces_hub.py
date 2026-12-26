"""Spaces checkpoint 4: the spaces hub (/spaces/), the "Your spaces" link,
and where people land. Old page addresses and sign-in only ever lead into
a space the person is an active member of, and that is open: the one they
opened last, else another, else the hub."""

from datetime import timedelta

from django.test import Client, TestCase
from django.utils import timezone

from couples import services as couples
from couples.models import Membership
from couples.test_space_isolation import PASSWORD, couple_space, friends_space, make_user, signed_in

OLD_PAGES = [("/space/", ""), ("/modes/", "modes/"), ("/play/?mode=truth", "play/?mode=truth"),
             ("/answers/", "answers/"), ("/settings/", "settings/")]


class Setup(TestCase):
    """Ann is in A (with Ben) and F (with Cy); Cy is also in B (with Dee)."""

    def setUp(self):
        self.ann, self.ben, self.cy, self.dee = (make_user(f"{n}@example.com") for n in ("ann", "ben", "cy", "dee"))
        self.a = couple_space(self.ann, self.ben)
        self.b = couple_space(self.cy, self.dee)
        self.f = friends_space(self.ann, self.cy)
        self.client = signed_in(self.ann)

    def opened(self, space, days_ago):
        Membership.objects.filter(user=self.ann, couple=space).update(
            last_opened_at=timezone.now() - timedelta(days=days_ago))

    def assert_old_pages_lead_to(self, space):
        for old, page in OLD_PAGES:
            with self.subTest(old):
                target = f"/s/{space.pk}/{page}" if space else ("/spaces/" if old != "/settings/" else None)
                response = self.client.get(old)
                if target is None:  # Without a space, Settings is the account's.
                    self.assertEqual(response.status_code, 200)
                else:
                    self.assertRedirects(response, target, fetch_redirect_response=False)


class LandingTests(Setup):
    def test_the_space_opened_last(self):
        self.opened(self.a, 2)
        self.opened(self.f, 1)
        self.assert_old_pages_lead_to(self.f)
        self.opened(self.a, 0)
        self.assert_old_pages_lead_to(self.a)

    def test_opening_a_page_of_a_space_makes_it_the_one_opened_last(self):
        self.opened(self.a, 0)
        self.client.get(f"/s/{self.f.pk}/modes/")
        self.assert_old_pages_lead_to(self.f)
        self.client.get(f"/api/s/{self.a.pk}/mode/")  # The API doesn't count: it isn't a visit.
        self.assert_old_pages_lead_to(self.f)

    def test_never_a_space_that_has_closed_since(self):
        self.opened(self.a, 2)
        self.opened(self.f, 1)
        couples.close_couple(self.cy, self.f)
        self.assert_old_pages_lead_to(self.a)

    def test_never_one_marked_closed_without_its_memberships_ending(self):
        self.opened(self.a, 2)
        self.opened(self.f, 1)
        type(self.f).objects.filter(pk=self.f.pk).update(closed_at=timezone.now())
        self.assert_old_pages_lead_to(self.a)

    def test_never_a_space_she_has_left(self):
        self.opened(self.a, 2)
        self.opened(self.f, 1)
        Membership.objects.filter(user=self.ann, couple=self.f).update(left_at=timezone.now())
        self.assert_old_pages_lead_to(self.a)

    def test_the_hub_once_none_is_left(self):
        couples.close_couple(self.ann, self.a)
        Membership.objects.filter(user=self.ann, couple=self.f).update(left_at=timezone.now())
        self.assert_old_pages_lead_to(None)

    def test_never_someone_elses(self):
        Membership.objects.filter(user=self.cy, couple=self.b).update(last_opened_at=timezone.now())
        self.opened(self.a, 3)
        for old, _ in OLD_PAGES:
            self.assertNotIn(str(self.b.pk), self.client.get(old)["Location"])

    def test_signing_in_lands_in_the_space_opened_last(self):
        self.opened(self.a, 2)
        self.opened(self.f, 1)
        response = Client().post("/accounts/login/", {"username": "ann@example.com", "password": PASSWORD},
                                 follow=True)
        self.assertEqual(response.redirect_chain[-1][0], f"/s/{self.f.pk}/")

    def test_leaving_a_space_leads_to_the_hub(self):
        response = self.client.post(f"/s/{self.a.pk}/", {"action": "leave_couple", "confirm": "yes"})
        self.assertRedirects(response, "/spaces/", fetch_redirect_response=False)


class HubTests(Setup):
    def hub(self, client=None):
        response = (client or self.client).get("/spaces/")
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_it_lists_each_open_space_with_its_own_address_and_no_one_elses(self):
        html = self.hub()
        self.assertIn(f'href="/s/{self.a.pk}/"', html)
        self.assertIn(f'href="/s/{self.f.pk}/"', html)
        self.assertIn("Couple space with Ben", html)
        self.assertIn("Friends space with Cy", html)
        self.assertNotIn(str(self.b.pk), html)
        self.assertNotIn("Dee", html)

    def test_each_space_says_how_many_notifications_are_new_in_it(self):
        from notifications import services as notifications

        notifications.notify(self.ann.pk, self.f.pk, notifications.CHAT)
        html = self.hub()
        self.assertIn("Friends space with Cy · 1 new", html)
        self.assertNotIn("Couple space with Ben ·", html)

    def test_closed_and_left_spaces_are_not_listed(self):
        couples.close_couple(self.ben, self.a)
        Membership.objects.filter(user=self.ann, couple=self.f).update(left_at=timezone.now())
        html = self.hub()
        self.assertNotIn(f"/s/{self.a.pk}", html)
        self.assertNotIn(f"/s/{self.f.pk}", html)
        self.assertIn("Your couple space has closed.", html)  # The closure notice, as before.

    def test_starting_a_couple_space_is_offered_only_without_one(self):
        self.assertNotIn('value="create_couple"', self.hub())
        couples.close_couple(self.ann, self.a)
        html = self.hub()
        self.assertIn('value="create_couple"', html)
        self.assertIn('name="invite_link"', html)  # Joining is always offered.

    def test_starting_one_from_the_hub_opens_it(self):
        # (With a friends space kept, from spaces checkpoint 6.)
        couples.close_couple(self.ann, self.a)
        couples.close_couple(self.ann, self.f)
        response = self.client.post("/spaces/", {"action": "create_couple"})
        new = Membership.objects.active().get(user=self.ann, space_kind="couple").couple
        self.assertRedirects(response, f"/s/{new.pk}/", fetch_redirect_response=False)

    def test_space_actions_are_never_guessed_from_the_hub(self):
        response = self.client.post("/spaces/", {"action": "leave_couple", "confirm": "yes"})
        self.assertRedirects(response, "/spaces/", fetch_redirect_response=False)
        self.a.refresh_from_db()
        self.f.refresh_from_db()
        self.assertIsNone(self.a.closed_at)
        self.assertIsNone(self.f.closed_at)

    def test_someone_without_a_space_starts_or_joins_one_there(self):
        solo = signed_in(make_user("solo@example.com"))
        self.assertRedirects(solo.get("/space/"), "/spaces/", fetch_redirect_response=False)
        html = self.hub(solo)
        self.assertNotIn('id="space-list"', html)
        self.assertIn('value="create_couple"', html)

    def test_signed_out_visitors_sign_in_first(self):
        response = Client().get("/spaces/")
        self.assertTrue(response["Location"].startswith("/accounts/login/"))

    def test_each_space_page_links_to_the_hub(self):
        html = self.client.get(f"/s/{self.f.pk}/us/").content.decode()
        self.assertRegex(html, r'(?s)href="/spaces/".*?Your spaces')
