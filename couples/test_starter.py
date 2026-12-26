"""Three quick picks (couples.starter; owner, 2026-12-24): play first, sign up
after, dare your person, and they guess before they have an account."""

import re
from urllib.parse import unquote

from django.core.cache import cache
from django.test import Client, TestCase

from accounts.export import export_for
from couples import services, starter
from couples.for_tests import the_space
from couples.models import COUPLE, FRIENDS, Picks
from couples.tests import make_user

ABA = {"q0": "a", "q1": "b", "q2": "a"}
SIGN_UP = {"display_name": "Eniola", "email": "eni@example.com", "password1": "pw-for-tests-1",
           "password2": "pw-for-tests-1", "confirm_age": "on", "agree_terms": "on", "agree_sensitive": "on",
           "agree_transfer": "on"}


def signed_in(user):
    client = Client()
    client.force_login(user)
    return client


class Base(TestCase):
    def setUp(self):
        cache.clear()

    def named(self, email, name):
        user = make_user(email)
        user.display_name = name
        user.save()
        return user


class StartingTests(Base):
    def test_the_front_page_leads_with_play(self):
        page = Client().get("/").content.decode()
        self.assertIn('class="button" href="/start/"', page)
        self.assertLess(page.index('href="/start/"'), page.index('href="/accounts/login/"', page.index('href="/start/"')))

    def test_picks_come_before_the_form_and_are_kept_with_the_account(self):
        visitor = Client()
        self.assertContains(visitor.get("/start/"), "A free Saturday")
        self.assertRedirects(visitor.post("/start/", {"who": "couple", **ABA}), "/accounts/register/")
        self.assertContains(visitor.get("/accounts/register/"), "Save your three picks")
        done = visitor.post("/accounts/register/", SIGN_UP)
        row = Picks.objects.get()
        self.assertEqual((row.picks, row.author.email, row.couple.kind), ("aba", "eni@example.com", COUPLE))
        self.assertRedirects(done, f"/s/{row.couple_id}/welcome/", fetch_redirect_response=False)
        page = visitor.get(done.url).content.decode()
        self.assertIn("You planted a seed", page)
        link = re.search(r"http://testserver/invite/#[A-Za-z0-9_-]+", page).group(0)
        message = unquote(re.search(r'href="https://wa\.me/\?text=([^"]+)"', page).group(1))
        self.assertEqual(message, f"I bet you can't get 3 out of 3 about me: {link}")
        self.assertNotIn(starter.MADE, visitor.session)

    def test_a_friend_gets_a_friends_space(self):
        visitor = Client()
        visitor.post("/start/", {"who": "friends", **ABA})
        visitor.post("/accounts/register/", SIGN_UP)
        self.assertEqual(Picks.objects.get().couple.kind, FRIENDS)

    def test_unfinished_or_made_up_picks_are_not_kept(self):
        for wrong in ({}, {"q0": "a", "q1": "b"}, {**ABA, "q2": "c"}, {**ABA, "q2": "aa"}):
            visitor = Client()
            self.assertRedirects(visitor.post("/start/", {"who": "couple", **wrong}), "/start/")
            self.assertNotIn(starter.MADE, visitor.session)

    def test_signing_up_without_playing_works_as_before(self):
        self.assertRedirects(Client().post("/accounts/register/", SIGN_UP), "/space/", fetch_redirect_response=False)
        self.assertFalse(Picks.objects.exists())

    def test_someone_with_an_invitation_waiting_joins_that_instead(self):
        ann = self.named("ann@example.com", "Ann")
        token = services.create_invitation(ann, services.create_couple(ann))
        visitor = Client()
        visitor.post("/start/", {"who": "couple", **ABA})
        visitor.post("/invite/", {"token": token})
        self.assertRedirects(visitor.post("/accounts/register/", SIGN_UP), "/space/", fetch_redirect_response=False)
        self.assertFalse(Picks.objects.exists())

    def test_signed_in_people_go_to_their_space(self):
        self.assertRedirects(signed_in(make_user("ann@example.com")).get("/start/"), "/space/",
                             fetch_redirect_response=False)


class DareTests(Base):
    def setUp(self):
        super().setUp()
        self.ann, self.ben = self.named("ann@example.com", "Ann"), self.named("ben@example.com", "Ben")
        self.space = services.create_couple(self.ann)
        starter.save_picks(self.ann, self.space, "aba")
        self.token = services.create_invitation(self.ann, self.space)
        self.visitor = Client()
        self.visitor.post("/invite/", {"token": self.token})

    def test_whoever_opens_the_link_guesses_without_an_account(self):
        page = self.visitor.get("/invite/welcome/").content.decode()
        self.assertIn("Ann bets you can", page)
        self.assertNotIn("picked: ", page)
        self.assertNotIn('"aba"', page)  # Nothing on the page gives the answers away.
        self.visitor.post("/invite/guess/", {"q0": "a", "q1": "a", "q2": "a"})
        page = self.visitor.get("/invite/welcome/").content.decode()
        self.assertIn("2 out of 3", page)
        self.assertIn("Ann picked: Guarding the food", page)
        self.assertIn('href="/accounts/register/"', page)
        self.assertFalse(Picks.objects.exclude(guess="").exists())  # Not kept unless they join.

    def test_there_is_one_go_per_visit(self):
        self.visitor.post("/invite/guess/", {"q0": "b", "q1": "a", "q2": "b"})
        self.visitor.post("/invite/guess/", ABA)
        self.assertContains(self.visitor.get("/invite/welcome/"), "0 out of 3")

    def test_a_link_that_stopped_working_shows_nobodys_picks(self):
        services.revoke_invitations(self.ann, self.space)
        self.visitor.post("/invite/guess/", ABA)
        page = self.visitor.get("/invite/welcome/").content.decode()
        self.assertIn("This link has stopped working", page)
        self.assertNotIn("A free Saturday", page)

    def test_joining_keeps_the_guess_and_the_seed_sprouts(self):
        self.visitor.post("/invite/guess/", {"q0": "a", "q1": "a", "q2": "a"})
        self.visitor.force_login(self.ben)
        self.visitor.post("/invite/", {"token": self.token})
        joined = self.visitor.post("/spaces/", {"action": "accept_invite"})
        here = f"/s/{self.space.pk}/"
        self.assertRedirects(joined, f"{here}three/?joined=1", fetch_redirect_response=False)
        self.assertEqual(Picks.objects.get().guess, "aaa")
        page = self.visitor.get(joined.url).content.decode()
        self.assertIn("It sprouted", page)
        self.assertIn("Your turn: three for Ann to guess", page)
        self.assertContains(signed_in(self.ann).get(here), "Ben got 2 out of 3 about you")

    def test_a_plain_invitation_keeps_its_plain_welcome(self):
        cat = self.named("cat@example.com", "Cat")
        token = services.create_invitation(cat, services.create_couple(cat))
        visitor = Client()
        visitor.post("/invite/", {"token": token})
        self.assertContains(visitor.get("/invite/welcome/"), "Cat invited you to play")


class TogetherTests(Base):
    def setUp(self):
        super().setUp()
        self.ann, self.ben = self.named("ann@example.com", "Ann"), self.named("ben@example.com", "Ben")
        self.space = services.create_couple(self.ann)
        starter.save_picks(self.ann, self.space, "aba")
        services.redeem_invitation(self.ben, services.create_invitation(self.ann, self.space))
        self.here = f"/s/{self.space.pk}/three/"

    def test_guess_then_pick_then_the_other_guesses(self):
        ann, ben = signed_in(self.ann), signed_in(self.ben)
        self.assertContains(ben.get(f"/s/{self.space.pk}/"), "Guess Ann's three picks")
        page = ben.get(self.here).content.decode()
        self.assertIn('name="action" value="guess"', page)
        self.assertNotIn("picked: ", page)
        ben.post(self.here, {"action": "guess", **ABA})
        self.assertContains(ben.get(self.here), "You got 3 out of 3 about Ann")
        ben.post(self.here, {"action": "pick", "q0": "b", "q1": "b", "q2": "b"})
        self.assertContains(ann.get(self.here), 'name="action" value="guess"')
        ann.post(self.here, {"action": "guess", **ABA})
        self.assertContains(ann.get(self.here), "You got 1 out of 3 about Ben")
        self.assertIsNone(starter.state(self.ann, self.space)["todo"])

    def test_picks_and_guesses_are_made_once(self):
        ben = signed_in(self.ben)
        ben.post(self.here, {"action": "guess", **ABA})
        ben.post(self.here, {"action": "guess", "q0": "b", "q1": "b", "q2": "b"})
        signed_in(self.ann).post(self.here, {"action": "pick", "q0": "b", "q1": "b", "q2": "b"})
        row = Picks.objects.get(author=self.ann)
        self.assertEqual((row.picks, row.guess), ("aba", "aba"))

    def test_nobody_can_guess_their_own(self):
        self.assertFalse(starter.save_guess(self.ann, self.space, "aba"))

    def test_other_people_cannot_see_them(self):
        self.assertEqual(signed_in(self.named("cat@example.com", "Cat")).get(self.here).status_code, 404)

    def test_they_are_in_your_data_and_go_with_the_space(self):
        starter.save_guess(self.ben, self.space, "bbb")
        mine = export_for(self.ann)["spaces"][0]["three_quick_picks"]
        self.assertEqual(mine["your_picks"][0], {"about": "A free Saturday", "answer": "Sleep till noon"})
        self.assertEqual(mine["their_guess"][0]["answer"], "Out by nine")
        self.assertEqual(export_for(self.ben)["spaces"][0]["three_quick_picks"]["your_picks"], [])
        self.space.delete()
        self.assertFalse(Picks.objects.exists())

    def test_an_older_space_is_not_nagged(self):
        Picks.objects.all().delete()
        self.assertNotContains(signed_in(self.ann).get(f"/s/{self.space.pk}/"), "three picks")
        self.assertEqual(the_space(self.ann).pk, self.space.pk)

    def test_a_space_for_one_has_things_to_do_while_you_wait(self):
        cat = self.named("cat@example.com", "Cat")
        space = services.create_couple(cat)
        self.assertContains(signed_in(cat).get(f"/s/{space.pk}/"), "Make it a dare")
        page = signed_in(cat).get(f"/s/{space.pk}/us/").content.decode()
        for words in ("While you wait", "Make it a dare", "Put it on your phone", "Turn on alerts", "Add to Home Screen"):
            self.assertIn(words, page)
        starter.save_picks(cat, space, "bbb")
        page = signed_in(cat).get(f"/s/{space.pk}/").content.decode()
        self.assertIn("Dare your partner", page)
        self.assertNotIn("Make it a dare", page)

    def test_picks_nobody_signed_up_with_go_when_the_visit_runs_out(self):
        from datetime import timedelta

        from django.contrib.sessions.models import Session
        from django.utils import timezone

        from accounts.deletion import purge_due

        visitor = Client()
        visitor.post("/start/", {"who": "couple", **ABA})
        purge_due()
        self.assertEqual(Session.objects.count(), 1)
        purge_due(now=timezone.now() + timedelta(days=15))
        self.assertEqual(Session.objects.count(), 0)


class BothStartedTests(Base):
    """Two people who each tapped Play before either sent a link."""

    def setUp(self):
        super().setUp()
        self.ann, self.ben = self.named("ann@example.com", "Ann"), self.named("ben@example.com", "Ben")
        self.space, self.other = services.create_couple(self.ann), services.create_couple(self.ben)
        starter.save_picks(self.ann, self.space, "aba")
        starter.save_picks(self.ben, self.other, "bbb")
        self.client = signed_in(self.ben)
        self.client.post("/invite/", {"token": services.create_invitation(self.ann, self.space)})

    def test_joining_from_a_space_with_nobody_else_in_it_is_a_plain_yes(self):
        page = self.client.get(f"/s/{self.other.pk}/").content.decode()
        self.assertIn("nobody else is in it", page)
        self.assertNotIn("your current partner lose access", page)
        self.client.post(f"/s/{self.other.pk}/", {"action": "accept_invite", "confirm_switch": "yes"})
        self.assertEqual(services.partner_in(self.ann, self.space), self.ben)
        # Their own three came along, for Ann to guess.
        self.assertEqual(Picks.objects.get(couple=self.space, author=self.ben).picks, "bbb")

    def test_a_space_with_someone_in_it_still_asks_first(self):
        cat = self.named("cat@example.com", "Cat")
        services.redeem_invitation(cat, services.create_invitation(self.ben, self.other))
        self.assertIn("your current partner lose access", self.client.get(f"/s/{self.other.pk}/").content.decode())

    def test_the_waiting_page_learns_when_they_join(self):
        ann, here = signed_in(self.ann), f"/api/s/{self.space.pk}/here/"
        self.assertEqual(ann.get(here).json(), {"here": False})
        self.client.post(f"/s/{self.other.pk}/", {"action": "accept_invite", "confirm_switch": "yes"})
        self.assertEqual(ann.get(here).json(), {"here": True})
        self.assertEqual(signed_in(self.named("dan@example.com", "Dan")).get(here).status_code, 404)

    def test_a_link_made_earlier_can_be_shown_again_by_the_device_that_made_it(self):
        ann = signed_in(self.ann)
        page = ann.get(f"/s/{self.space.pk}/").content.decode()
        pending = services.pending_invitation(self.ann, self.space)
        self.assertIn(f'data-invite="{pending.pk}" hidden', page)
        self.assertIn('id="invite-url"></p>', page)  # The server only has its fingerprint.
        self.assertNotIn("/invite/#", page.replace("/invite/#…", ""))
