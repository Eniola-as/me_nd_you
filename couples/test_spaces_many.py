"""Spaces checkpoint 6 (owner, 2026-11-27): several spaces per person.

- Each person: at most one active couple space and five friends spaces.
- One space per pair: the same two people never share a second space, of
  either kind; refused with a clear message, also when two invitations are
  accepted at the same moment.
- Joining a friends space never closes anything. Joining another couple
  space needs confirming, then closes only the old couple space.
- Account deletion closes every space the account is in."""

import threading
from unittest import skipUnless

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from accounts import deletion
from couples import services
from couples.models import COUPLE, FRIENDS, Couple, Membership
from couples.test_space_isolation import make_user, signed_in


def invite(owner, space):
    return services.create_invitation(owner, space)


def open_spaces(user):
    return set(Membership.objects.active().filter(user=user, couple__closed_at__isnull=True)
               .values_list("couple_id", flat=True))


class Setup(TestCase):
    def setUp(self):
        self.ann, self.ben, self.cy = (make_user(f"{n}@example.com") for n in ("ann", "ben", "cy"))
        self.a = services.create_couple(self.ann)  # Ann's couple space,
        services.redeem_invitation(self.ben, invite(self.ann, self.a))  # with Ben.


class FriendsSpaceTests(Setup):
    def test_starting_a_friends_space_keeps_the_couple_space(self):
        f = services.create_space(self.ann, FRIENDS)
        self.assertEqual(f.kind, FRIENDS)
        self.assertEqual(open_spaces(self.ann), {self.a.pk, f.pk})
        self.assertEqual(Membership.objects.get(user=self.ann, couple=f).space_kind, FRIENDS)

    def test_joining_a_friends_space_never_closes_the_couple_space(self):
        f = services.create_space(self.cy, FRIENDS)
        joined = services.redeem_invitation(self.ann, invite(self.cy, f))
        self.assertEqual(joined, f)
        self.assertEqual(open_spaces(self.ann), {self.a.pk, f.pk})
        self.assertEqual(Membership.objects.get(user=self.ann, couple=f).space_kind, FRIENDS)
        self.a.refresh_from_db()
        self.assertIsNone(self.a.closed_at)

    def test_the_invitation_says_its_kind_and_joins_without_a_switch(self):
        f = services.create_space(self.cy, FRIENDS)
        state, inviter, kind = services.invitation_for(self.ann, invite(self.cy, f))
        self.assertEqual((state, kind), (services.JOIN, FRIENDS))

    def test_at_most_five_friends_spaces_each(self):
        for _ in range(services.MAX_FRIENDS_SPACES):
            services.create_space(self.ann, FRIENDS)
        with self.assertRaises(services.FriendsLimit):
            services.create_space(self.ann, FRIENDS)
        dee = make_user("dee@example.com")
        theirs = services.create_space(dee, FRIENDS)
        token = invite(dee, theirs)
        with self.assertRaises(services.FriendsLimit):
            services.invitation_for(self.ann, token)
        with self.assertRaises(services.FriendsLimit):
            services.redeem_invitation(self.ann, token)
        self.assertEqual(Membership.objects.active().filter(user=self.ann, space_kind=FRIENDS).count(), 5)
        # Leaving one frees a place.
        services.close_couple(self.ann, Membership.objects.active().filter(user=self.ann, space_kind=FRIENDS)
                              .first().couple)
        services.redeem_invitation(self.ann, token)

    def test_still_one_couple_space_each(self):
        with self.assertRaises(services.AlreadyInCouple):
            services.create_couple(self.ann)
        services.create_space(self.cy, FRIENDS)  # A friends space doesn't count.
        services.create_couple(self.cy)


class SwitchingCoupleSpacesTests(Setup):
    def test_a_new_couple_space_closes_only_the_old_couple_space_after_confirming(self):
        f = services.create_space(self.ann, FRIENDS)
        services.redeem_invitation(self.cy, invite(self.ann, f))
        dee = make_user("dee@example.com")
        d = services.create_couple(dee)
        token = invite(dee, d)
        self.assertEqual(services.invitation_for(self.ann, token)[0], services.SWITCH)
        with self.assertRaises(services.SwitchNeedsConfirmation):
            services.redeem_invitation(self.ann, token)
        self.assertEqual(open_spaces(self.ann), {self.a.pk, f.pk})
        services.redeem_invitation(self.ann, token, switch=True)
        self.assertEqual(open_spaces(self.ann), {d.pk, f.pk})  # The friends space stays.
        self.assertIsNotNone(Couple.objects.get(pk=self.a.pk).closed_at)
        self.assertEqual(open_spaces(self.cy), {f.pk})


class OneSpacePerPairTests(Setup):
    def test_a_couple_cant_also_share_a_friends_space(self):
        f = services.create_space(self.ben, FRIENDS)
        token = invite(self.ben, f)
        with self.assertRaises(services.AlreadySharing) as refused:
            services.invitation_for(self.ann, token)
        self.assertEqual(str(refused.exception),
                         "You already share a space with Ben. Two people can share only one space.")
        with self.assertRaises(services.AlreadySharing):
            services.redeem_invitation(self.ann, token)
        self.assertEqual(open_spaces(self.ann), {self.a.pk})
        self.assertIsNone(f.invitations.get().used_at)  # Still usable by someone else.

    def test_friends_cant_also_share_a_couple_space_or_a_second_friends_space(self):
        f = services.create_space(self.cy, FRIENDS)
        services.redeem_invitation(self.ann, invite(self.cy, f))  # Ann and Cy are friends.
        for kind in (COUPLE, FRIENDS):
            with self.subTest(kind=kind):
                Membership.objects.filter(user=self.cy, space_kind=COUPLE).update(left_at=timezone.now())
                space = services.create_space(self.cy, kind)
                with self.assertRaises(services.AlreadySharing):
                    services.redeem_invitation(self.ann, invite(self.cy, space), switch=True)
        self.a.refresh_from_db()
        self.assertIsNone(self.a.closed_at)  # Refused before anything closed.

    def test_once_the_shared_space_closes_they_may_share_another(self):
        services.close_couple(self.ann, self.a)
        f = services.create_space(self.ben, FRIENDS)
        services.redeem_invitation(self.ann, invite(self.ben, f))
        self.assertEqual(open_spaces(self.ann), {f.pk})

    def test_the_space_page_explains_the_refusal(self):
        f = services.create_space(self.ben, FRIENDS)
        client = signed_in(self.ann)
        client.post("/invite/", {"token": invite(self.ben, f)})
        html = client.get("/spaces/").content.decode()
        self.assertIn("You already share a space with Ben. Two people can share only one space.", html)
        response = client.post("/spaces/", {"action": "accept_invite"}, follow=True)
        self.assertEqual(open_spaces(self.ann), {self.a.pk})
        self.assertNotIn("joined", response.content.decode())


class SameMomentTests(TestCase):
    """Two invitations between the same two people, accepted one after the
    other (as SQLite runs them): the second is refused. The same at the
    same moment on PostgreSQL: ConcurrentPairTests."""

    def test_the_second_of_two_crossed_invitations_is_refused(self):
        ann, ben = make_user("ann@example.com"), make_user("ben@example.com")
        c = services.create_couple(ann)
        f = services.create_space(ben, FRIENDS)
        to_ben, to_ann = invite(ann, c), invite(ben, f)
        services.redeem_invitation(ben, to_ben)
        with self.assertRaises(services.AlreadySharing):
            services.redeem_invitation(ann, to_ann)


@skipUnless(connection.vendor == "postgresql", "Real concurrency needs PostgreSQL.")
class ConcurrentPairTests(TransactionTestCase):
    serialized_rollback = True

    def test_two_crossed_invitations_accepted_at_once_make_one_shared_space(self):
        for attempt in range(5):
            ann, ben = make_user(f"ann{attempt}@example.com"), make_user(f"ben{attempt}@example.com")
            c = services.create_couple(ann)
            f = services.create_space(ben, FRIENDS)
            to_ben, to_ann = invite(ann, c), invite(ben, f)
            barrier, results = threading.Barrier(2), []

            def accept(user, token):
                try:
                    barrier.wait()
                    services.redeem_invitation(user, token)
                    results.append("ok")
                except services.InvitationError as error:
                    results.append(type(error).__name__)
                finally:
                    connection.close()

            threads = [threading.Thread(target=accept, args=(ben, to_ben)),
                       threading.Thread(target=accept, args=(ann, to_ann))]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            with self.subTest(attempt=attempt):
                self.assertEqual(sorted(results), ["AlreadySharing", "ok"])
                shared = open_spaces(ann) & open_spaces(ben)
                self.assertEqual(len(shared), 1)


class AccountDeletionTests(Setup):
    def test_it_closes_every_space(self):
        f = services.create_space(self.ann, FRIENDS)
        services.redeem_invitation(self.cy, invite(self.ann, f))
        closed = deletion.request_deletion(self.ann)
        self.assertEqual({space.pk for space in closed}, {self.a.pk, f.pk})
        self.assertEqual(open_spaces(self.ben) | open_spaces(self.cy), set())


class HubTests(Setup):
    def test_starting_a_friends_space_from_the_hub(self):
        client = signed_in(self.ann)
        html = client.get("/spaces/").content.decode()
        self.assertIn('value="create_friends"', html)
        self.assertNotIn('value="create_couple"', html)  # She has one.
        response = client.post("/spaces/", {"action": "create_friends"})
        f = Membership.objects.active().get(user=self.ann, space_kind=FRIENDS).couple
        self.assertRedirects(response, f"/s/{f.pk}/", fetch_redirect_response=False)
        page = client.get(f"/s/{f.pk}/").content.decode()
        self.assertIn("Your friends space", page)
        self.assertIn("Invite your friend", page)

    def test_no_more_once_at_five(self):
        for _ in range(services.MAX_FRIENDS_SPACES):
            services.create_space(self.ann, FRIENDS)
        self.assertNotIn('value="create_friends"', signed_in(self.ann).get("/spaces/").content.decode())

    def test_with_a_friends_space_a_couple_space_can_still_be_started(self):
        services.close_couple(self.ann, self.a)
        f = services.create_space(self.ann, FRIENDS)
        client = signed_in(self.ann)
        self.assertIn('value="create_couple"', client.get("/spaces/").content.decode())
        client.post("/spaces/", {"action": "create_couple"})
        self.assertEqual(len(open_spaces(self.ann)), 2)
        self.assertIn(f.pk, open_spaces(self.ann))

    def test_a_friends_invitation_says_so(self):
        f = services.create_space(self.cy, FRIENDS)
        client = signed_in(self.ann)
        client.post("/invite/", {"token": invite(self.cy, f)})
        self.assertIn("private friends space?", client.get("/spaces/").content.decode())
        client.post("/spaces/", {"action": "accept_invite"})
        self.assertEqual(open_spaces(self.ann), {self.a.pk, f.pk})


class ReopenTests(Setup):
    def test_an_admin_reopening_never_breaks_the_rules(self):
        services.close_couple(self.ann, self.a)
        f = services.create_space(self.ben, FRIENDS)
        services.redeem_invitation(self.ann, invite(self.ben, f))  # They became friends since.
        self.assertEqual(services.reopen_couple(self.a), [])  # Neither comes back: they share F.
        self.assertIsNotNone(Couple.objects.get(pk=self.a.pk).closed_at)  # So it stays closed.
        services.close_couple(self.ann, f)
        dee = make_user("dee@example.com")
        services.redeem_invitation(dee, invite(self.ben, services.create_couple(self.ben)))
        self.assertEqual([u.email for u in services.reopen_couple(self.a)], ["ann@example.com"])
