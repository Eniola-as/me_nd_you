"""play.management.commands.leave_who_knows: the rollback step for Who
Knows Who Best. Only counts unless --apply; then nothing is deleted."""

from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from chat.tests import make_couple
from play.models import CoupleMode


class LeaveWhoKnowsTests(TestCase):
    def setUp(self):
        self.playing, _ = make_couple("ann@example.com", "ben@example.com")
        self.asked, (cat, _) = make_couple("cat@example.com", "dan@example.com")
        self.other, _ = make_couple("eve@example.com", "fay@example.com")
        CoupleMode.objects.create(couple=self.playing, mode="who_knows", version=3)
        CoupleMode.objects.create(couple=self.asked, mode="truth", version=5, pending_mode="who_knows",
                                  requested_by=cat)
        CoupleMode.objects.create(couple=self.other, mode="emoji", version=2)

    def run_it(self, *args):
        out = StringIO()
        call_command("leave_who_knows", *args, stdout=out)
        return out.getvalue()

    def rows(self):
        return {row.couple_id: (row.mode, row.pending_mode, row.requested_by_id, row.version)
                for row in CoupleMode.objects.all()}

    def test_a_dry_run_only_counts(self):
        before = self.rows()
        self.assertIn("Playing it: 1 space(s). Asked to switch to it: 1 space(s).", self.run_it())
        self.assertEqual(self.rows(), before)

    def test_apply_moves_them_and_deletes_nothing(self):
        self.assertIn("Moved to Questions: 1 space(s). Requests taken back: 1.", self.run_it("--apply"))
        self.assertEqual(self.rows(), {self.playing.pk: ("questions", "", None, 4),
                                       self.asked.pk: ("truth", "", None, 6),
                                       self.other.pk: ("emoji", "", None, 2)})

    def test_twice_changes_nothing_more(self):
        self.run_it("--apply")
        after = self.rows()
        self.assertIn("Playing it: 0 space(s).", self.run_it("--apply"))
        self.assertEqual(self.rows(), after)
