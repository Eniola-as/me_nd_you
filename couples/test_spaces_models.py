"""Spaces, checkpoint 1 (owner, 2026-11-27): every space has a type, Couple
or Friends, and existing spaces are Couple. The database allows several
active spaces per person but at most one Couple space, and never the same
person twice in one space. Nothing else changes yet: the app still offers
one space per person until checkpoint 6."""

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from couples.models import COUPLE, FRIENDS, Couple, Membership

PASSWORD = "a-long-passphrase-1"


def user(email):
    return get_user_model().objects.create_user(email=email, password=PASSWORD)


class SpaceTypeTests(TestCase):
    def test_a_new_space_is_a_couple_space_unless_made_friends(self):
        self.assertEqual(Couple.objects.create().kind, COUPLE)
        self.assertEqual(Couple.objects.create(kind=FRIENDS).kind, FRIENDS)

    def test_a_membership_carries_its_spaces_type(self):
        ann = user("ann@example.com")
        couple = Couple.objects.create()
        self.assertEqual(Membership.objects.create(couple=couple, user=ann, slot=1).space_kind, COUPLE)

    def test_a_membership_remembers_when_it_was_last_opened(self):
        ann = user("ann@example.com")
        membership = Membership.objects.create(couple=Couple.objects.create(), user=ann, slot=1)
        self.assertIsNone(membership.last_opened_at)


class SpaceRuleTests(TestCase):
    def setUp(self):
        self.ann = user("ann@example.com")

    def join(self, space, who=None, slot=1):
        with transaction.atomic():
            return Membership.objects.create(couple=space, user=who or self.ann, slot=slot,
                                             space_kind=space.kind)

    def test_one_couple_space_and_friends_spaces_alongside(self):
        self.join(Couple.objects.create())
        self.join(Couple.objects.create(kind=FRIENDS))
        self.join(Couple.objects.create(kind=FRIENDS))
        self.assertEqual(Membership.objects.active().filter(user=self.ann).count(), 3)

    def test_never_two_active_couple_spaces(self):
        self.join(Couple.objects.create())
        with self.assertRaises(IntegrityError):
            self.join(Couple.objects.create())

    def test_never_twice_in_the_same_space(self):
        space = Couple.objects.create(kind=FRIENDS)
        self.join(space)
        with self.assertRaises(IntegrityError):
            self.join(space, slot=2)

    def test_a_space_you_left_doesnt_count(self):
        old = self.join(Couple.objects.create())
        Membership.objects.filter(pk=old.pk).update(left_at="2026-11-27T00:00:00Z")
        self.join(Couple.objects.create())

    def test_still_two_people_per_space(self):
        space = Couple.objects.create(kind=FRIENDS)
        self.join(space, slot=1)
        self.join(space, who=user("ben@example.com"), slot=2)
        with self.assertRaises(IntegrityError):
            self.join(space, who=user("cy@example.com"), slot=2)


class SpacesMigrationTests(TransactionTestCase):
    serialized_rollback = True
    BEFORE = [("couples", "0009_membership_save_answers")]
    AFTER = [("couples", "0010_spaces")]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
        super().tearDown()

    def test_existing_spaces_become_couple_and_undoing_restores_the_old_rule(self):
        old = self.migrate(self.BEFORE)
        ann = user("ann@example.com")
        space = old.get_model("couples", "Couple").objects.create()
        old.get_model("couples", "Membership").objects.create(couple=space, user_id=ann.pk, slot=1)

        new = self.migrate(self.AFTER)
        self.assertEqual(list(new.get_model("couples", "Couple").objects.values_list("kind", flat=True)), [COUPLE])
        self.assertEqual(list(new.get_model("couples", "Membership").objects.values_list("space_kind", flat=True)),
                         [COUPLE])

        old = self.migrate(self.BEFORE)
        with self.assertRaises(IntegrityError), transaction.atomic():  # One space per person again.
            other = old.get_model("couples", "Couple").objects.create()
            old.get_model("couples", "Membership").objects.create(couple=other, user_id=ann.pk, slot=1)

    def test_code_from_before_still_creates_couple_spaces(self):
        """During a deploy the old version keeps serving after the build has
        migrated: its inserts get the database defaults."""
        self.migrate(self.AFTER)
        old = MigrationExecutor(connection).loader.project_state(self.BEFORE).apps
        ann = user("ann@example.com")
        space = old.get_model("couples", "Couple").objects.create()
        old.get_model("couples", "Membership").objects.create(couple=space, user_id=ann.pk, slot=1)
        self.assertEqual(Couple.objects.values_list("kind", flat=True).get(pk=space.pk), COUPLE)
        self.assertEqual(Membership.objects.values_list("space_kind", flat=True).get(user=ann), COUPLE)
