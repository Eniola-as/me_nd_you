"""What "one day" means for the Daily Question (docs/DAILY_QUESTION_PLAN.md
§2, owner 2026-12-01): each space has one day, in one time zone, that
starts at 04:00 there; each day's question stays open until 04:00 two days
later, so at most two are open at once."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from chat.tests import make_couple
from play import days

UTC = ZoneInfo("UTC")


def at(zone, *parts):
    """A moment given as wall-clock time in a zone."""
    return datetime(*parts, tzinfo=ZoneInfo(zone))


class DayBoundaryTests(SimpleTestCase):
    def test_the_day_starts_at_4am_in_the_space_zone(self):
        self.assertEqual(days.day_of("Africa/Lagos", at("Africa/Lagos", 2026, 12, 2, 3, 59)), date(2026, 12, 1))
        self.assertEqual(days.day_of("Africa/Lagos", at("Africa/Lagos", 2026, 12, 2, 4, 0)), date(2026, 12, 2))
        self.assertEqual(days.day_of("Africa/Lagos", at("Africa/Lagos", 2026, 12, 2, 23, 59)), date(2026, 12, 2))

    def test_the_same_moment_is_a_different_day_in_another_zone(self):
        moment = datetime(2026, 12, 2, 3, 30, tzinfo=UTC)  # 04:30 in Lagos, 03:30 in London.
        self.assertEqual(days.day_of("Africa/Lagos", moment), date(2026, 12, 2))
        self.assertEqual(days.day_of("Europe/London", moment), date(2026, 12, 1))

    def test_start_and_close(self):
        self.assertEqual(days.starts_at("Africa/Lagos", date(2026, 12, 2)),
                         datetime(2026, 12, 2, 3, 0, tzinfo=UTC))
        # Open for two space days: until 04:00 on day N+2.
        self.assertEqual(days.closes_at("Africa/Lagos", date(2026, 12, 2)),
                         datetime(2026, 12, 4, 3, 0, tzinfo=UTC))

    def test_two_days_are_open_and_the_older_closes_at_4am(self):
        zone = "Africa/Lagos"
        self.assertEqual(days.open_days(zone, at(zone, 2026, 12, 3, 12, 0)), [date(2026, 12, 3), date(2026, 12, 2)])
        just_before = at(zone, 2026, 12, 4, 3, 59, 59)
        self.assertTrue(days.is_open(zone, date(2026, 12, 2), just_before))
        self.assertFalse(days.is_open(zone, date(2026, 12, 2), at(zone, 2026, 12, 4, 4, 0)))
        self.assertEqual(days.open_days(zone, at(zone, 2026, 12, 4, 4, 0)), [date(2026, 12, 4), date(2026, 12, 3)])
        # Not open before it starts.
        self.assertFalse(days.is_open(zone, date(2026, 12, 5), at(zone, 2026, 12, 4, 12, 0)))

    def test_spring_forward_in_london(self):
        # Clocks go forward at 01:00 GMT on 29 March 2026: 4am is 04:00 UTC
        # the day before and 03:00 UTC that day, so that day is 23 hours long.
        zone = "Europe/London"
        self.assertEqual(days.starts_at(zone, date(2026, 3, 28)), datetime(2026, 3, 28, 4, 0, tzinfo=UTC))
        self.assertEqual(days.starts_at(zone, date(2026, 3, 29)), datetime(2026, 3, 29, 3, 0, tzinfo=UTC))
        self.assertEqual(days.day_of(zone, datetime(2026, 3, 29, 2, 59, tzinfo=UTC)), date(2026, 3, 28))
        self.assertEqual(days.day_of(zone, datetime(2026, 3, 29, 3, 0, tzinfo=UTC)), date(2026, 3, 29))
        self.assertEqual(days.starts_at(zone, date(2026, 3, 29)) - days.starts_at(zone, date(2026, 3, 28)),
                         timedelta(hours=23))

    def test_fall_back_in_london(self):
        # Clocks go back at 02:00 BST on 25 October 2026: that day is 25 hours.
        zone = "Europe/London"
        self.assertEqual(days.starts_at(zone, date(2026, 10, 25)), datetime(2026, 10, 25, 4, 0, tzinfo=UTC))
        self.assertEqual(days.starts_at(zone, date(2026, 10, 24)), datetime(2026, 10, 24, 3, 0, tzinfo=UTC))
        self.assertEqual(days.day_of(zone, datetime(2026, 10, 25, 3, 30, tzinfo=UTC)), date(2026, 10, 24))
        self.assertEqual(days.starts_at(zone, date(2026, 10, 26)) - days.starts_at(zone, date(2026, 10, 25)),
                         timedelta(hours=24))

    def test_players_23_hours_apart_share_one_day_and_neither_is_locked_out(self):
        # The space is in Auckland (UTC+13 in December); a player in Honolulu
        # (UTC-10) is 23 hours behind. The day is the space's, whoever asks.
        space = "Pacific/Auckland"
        opened = days.starts_at(space, date(2026, 12, 2))  # 04:00 in Auckland.
        honolulu = ZoneInfo("Pacific/Honolulu")
        self.assertEqual(opened.astimezone(honolulu).hour, 5)  # 05:00 the day before, in Honolulu.
        # The Honolulu player answers at 22:00 their time on their 2 December:
        # 21:00 on 3 December in Auckland. The 2 December question is still open.
        late = datetime(2026, 12, 2, 22, 0, tzinfo=honolulu)
        self.assertTrue(days.is_open(space, date(2026, 12, 2), late))
        self.assertEqual(days.open_days(space, late), [date(2026, 12, 3), date(2026, 12, 2)])

    def test_naive_times_are_refused(self):
        with self.assertRaises(ValueError):
            days.day_of("Africa/Lagos", datetime(2026, 12, 2, 12, 0))


class ZoneNameTests(SimpleTestCase):
    def test_valid_names(self):
        for name in ("Africa/Lagos", "Europe/London", "America/Argentina/Buenos_Aires", "UTC"):
            self.assertTrue(days.is_valid_zone(name), name)

    def test_anything_else_is_refused(self):
        for name in ("", " ", "Lagos", "Mars/Olympus", "../../etc/passwd", "Africa/Lagos\x00", "a" * 200, None, 5):
            self.assertFalse(days.is_valid_zone(name), repr(name))

    def test_names_are_matched_without_case(self):
        self.assertEqual(days.clean_zone("africa/lagos"), "Africa/Lagos")
        self.assertEqual(days.clean_zone("  Europe/London "), "Europe/London")
        self.assertIsNone(days.clean_zone("Not/AZone"))

    def test_an_unknown_name_counts_as_utc(self):
        moment = datetime(2026, 12, 2, 3, 30, tzinfo=UTC)
        self.assertEqual(days.day_of("", moment), days.day_of("UTC", moment))
        self.assertEqual(days.day_of("Not/AZone", moment), days.day_of("UTC", moment))

    def test_labels(self):
        self.assertEqual(days.zone_label("Africa/Lagos"), "Lagos")
        self.assertEqual(days.zone_label("America/Port_of_Spain"), "Port of Spain")
        self.assertEqual(days.zone_label("America/Argentina/Buenos_Aires"), "Buenos Aires")
        self.assertEqual(days.zone_label("UTC"), "UTC")


class WhichZoneTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")

    def test_the_space_zone_once_it_is_set(self):
        self.couple.day_zone = "Africa/Lagos"
        self.ann.time_zone = "Europe/London"
        self.ann.save()
        self.assertEqual(days.space_zone(self.couple), "Africa/Lagos")

    def test_until_then_the_creators_zone_then_utc(self):
        self.assertEqual(days.space_zone(self.couple), "UTC")
        self.ben.time_zone = "Asia/Tokyo"  # Ben joined; Ann created it.
        self.ben.save()
        self.assertEqual(days.space_zone(self.couple), "UTC")
        self.ann.time_zone = "Europe/London"
        self.ann.save()
        self.assertEqual(days.space_zone(self.couple), "Europe/London")

    def test_a_person_uses_their_own_zone_else_the_spaces(self):
        self.couple.day_zone = "Africa/Lagos"
        self.couple.save()
        self.assertEqual(days.person_zone(self.ben, self.couple), "Africa/Lagos")
        self.ben.time_zone = "Asia/Tokyo"
        self.assertEqual(days.person_zone(self.ben, self.couple), "Asia/Tokyo")
        stranger = get_user_model().objects.create_user(email="cy@example.com", password="a-long-passphrase-1")
        self.assertEqual(days.person_zone(stranger), "UTC")
