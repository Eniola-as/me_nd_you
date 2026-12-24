"""One connection, or one person, can't take more than their share of the
sockets (play.flood, owner 2026-12-24)."""

from django.test import SimpleTestCase

from play import flood


class AllowanceTests(SimpleTestCase):
    def setUp(self):
        self.now = 0.0
        self.allowance = flood.Allowance(clock=lambda: self.now)

    def test_a_burst_then_a_steady_rate(self):
        self.assertTrue(all(self.allowance.take() for _ in range(flood.BURST)))
        self.assertFalse(self.allowance.take())
        self.now += 1
        self.assertEqual(sum(self.allowance.take() for _ in range(flood.BURST)), flood.PER_SECOND)

    def test_only_someone_who_keeps_on_is_cut_off(self):
        for _ in range(flood.BURST + flood.PATIENCE - 1):
            self.allowance.take()
        self.assertFalse(self.allowance.spent)
        self.allowance.take()
        self.assertTrue(self.allowance.spent)


class SocketCountTests(SimpleTestCase):
    def setUp(self):
        flood.reset()
        self.addCleanup(flood.reset)

    def test_one_person_can_hold_only_so_many(self):
        self.assertTrue(all(flood.opened(1) for _ in range(flood.SOCKETS_PER_PERSON)))
        self.assertFalse(flood.opened(1))
        self.assertTrue(flood.opened(2))
        flood.closed(1)
        self.assertTrue(flood.opened(1))
