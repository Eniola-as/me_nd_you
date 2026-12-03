"""Time zones for the Daily Question (docs/DAILY_QUESTION_PLAN.md §2, §5).

- Each person has a time zone, from their browser, changeable in Settings.
  It sets only that person's notification times.
- Each space has a time zone that sets its "day". It's taken from the
  browser of the person who created the space; either member can see and
  change it in the space's Settings.
- Pages send the browser's zone only while one of those isn't known yet; a
  zone that's already known is never changed except from Settings."""

import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

from accounts.consents import CONSENT_KINDS, record_consents
from accounts.export import export_for
from chat.tests import make_couple
from couples import services as couples
from couples.models import Couple
from notifications import services as notifications

PASSWORD = "a-long-passphrase-1"
CAPTURE = "/accounts/time-zone/"


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def squash(html):
    return " ".join(html.split())


class Setup(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")  # Ann created it.
        self.ann_client, self.ben_client = client_for(self.ann), client_for(self.ben)
        self.here = f"/s/{self.couple.pk}/"

    def reload(self):
        for obj in (self.ann, self.ben, self.couple):
            obj.refresh_from_db()


class FieldTests(Setup):
    def test_unknown_until_set(self):
        self.assertEqual(self.ann.time_zone, "")
        self.assertEqual(self.couple.day_zone, "")


class CaptureTests(Setup):
    def test_signed_out_is_refused(self):
        response = Client().post(CAPTURE, {"zone": "Africa/Lagos"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_post_only(self):
        self.assertEqual(self.ann_client.get(CAPTURE).status_code, 405)

    def test_the_browser_zone_fills_in_what_is_unknown(self):
        response = self.ann_client.post(CAPTURE, {"zone": "Africa/Lagos"})
        self.assertEqual(response.status_code, 204)
        self.reload()
        self.assertEqual(self.ann.time_zone, "Africa/Lagos")
        self.assertEqual(self.couple.day_zone, "Africa/Lagos")  # Ann created the space.

    def test_only_the_creator_sets_the_space_zone(self):
        self.ben_client.post(CAPTURE, {"zone": "Asia/Tokyo"})
        self.reload()
        self.assertEqual(self.ben.time_zone, "Asia/Tokyo")
        self.assertEqual(self.couple.day_zone, "")

    def test_a_known_zone_is_never_changed_by_the_browser(self):
        self.ann.time_zone = "Europe/London"
        self.ann.save()
        Couple.objects.filter(pk=self.couple.pk).update(day_zone="Europe/Paris")
        self.ann_client.post(CAPTURE, {"zone": "Africa/Lagos"})
        self.reload()
        self.assertEqual(self.ann.time_zone, "Europe/London")
        self.assertEqual(self.couple.day_zone, "Europe/Paris")

    def test_every_space_the_person_created_and_nothing_else(self):
        friends = couples.create_space(self.ann, "friends")
        other, (cy, dee) = make_couple("cy@example.com", "dee@example.com")
        cys = couples.create_space(cy, "friends")
        couples.redeem_invitation(self.ann, couples.create_invitation(cy, cys))
        self.ann_client.post(CAPTURE, {"zone": "Africa/Lagos"})
        friends.refresh_from_db()
        other.refresh_from_db()
        cys.refresh_from_db()
        self.assertEqual(friends.day_zone, "Africa/Lagos")
        self.assertEqual(other.day_zone, "")
        self.assertEqual(cys.day_zone, "")  # Cy created it.

    def test_a_bad_zone_changes_nothing(self):
        for bad in ("", "Lagos", "Mars/Olympus", "../../etc/passwd", "x" * 500):
            response = self.ann_client.post(CAPTURE, {"zone": bad})
            self.assertEqual(response.status_code, 400, bad)
        self.reload()
        self.assertEqual(self.ann.time_zone, "")
        self.assertEqual(self.couple.day_zone, "")

    def test_names_are_stored_in_their_proper_case(self):
        self.ann_client.post(CAPTURE, {"zone": "africa/lagos"})
        self.reload()
        self.assertEqual(self.ann.time_zone, "Africa/Lagos")

    def test_csrf_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.ann)
        self.assertEqual(client.post(CAPTURE, {"zone": "Africa/Lagos"}).status_code, 403)


class PagesAskOnlyWhileUnknownTests(Setup):
    def test_pages_send_the_zone_while_it_is_unknown(self):
        html = self.ann_client.get(self.here).content.decode()
        self.assertIn('id="time-zone-capture"', html)
        self.assertIn(CAPTURE, html)
        self.assertIn("resolvedOptions().timeZone", html)

    def test_and_stop_once_it_is_known(self):
        self.ann_client.post(CAPTURE, {"zone": "Africa/Lagos"})
        self.assertNotIn('id="time-zone-capture"', self.ann_client.get(self.here).content.decode())
        self.assertNotIn('id="time-zone-capture"', self.ann_client.get("/spaces/").content.decode())

    def test_a_joiner_is_asked_only_for_their_own(self):
        self.ann_client.post(CAPTURE, {"zone": "Africa/Lagos"})
        self.assertIn('id="time-zone-capture"', self.ben_client.get(self.here).content.decode())
        self.ben_client.post(CAPTURE, {"zone": "Asia/Tokyo"})
        self.assertNotIn('id="time-zone-capture"', self.ben_client.get(self.here).content.decode())

    def test_signed_out_pages_never_ask(self):
        self.assertNotIn('id="time-zone-capture"', Client().get("/accounts/login/").content.decode())


class ConsentFirstTests(Setup):
    """Found in the checkpoint 8 two-phone check: after a new notice, the
    consent page sent the zone, the server redirected that request to the
    consent page, nothing was saved, and the page never sent it again in
    that tab."""

    def setUp(self):
        super().setUp()
        new_notice = override_settings(POLICY_VERSION="beta-2099-01-01-1")  # Everyone re-confirms first.
        new_notice.enable()
        self.addCleanup(new_notice.disable)

    def test_not_sent_from_the_consent_page(self):
        html = self.ann_client.get("/accounts/consent/?next=/spaces/").content.decode()
        self.assertIn("Before you continue", html)
        self.assertNotIn('id="time-zone-capture"', html)

    def test_nor_from_the_privacy_notice_before_confirming(self):
        self.assertNotIn('id="time-zone-capture"', self.ann_client.get("/privacy/").content.decode())

    def test_sent_from_the_first_page_after_confirming(self):
        record_consents(self.ann, CONSENT_KINDS)
        self.assertIn('id="time-zone-capture"', self.ann_client.get(self.here).content.decode())

    def test_marked_as_sent_only_once_the_server_saved_it(self):
        script = self.ann_client.get("/privacy/").content.decode()  # Still unconfirmed: no script at all.
        self.assertNotIn('id="time-zone-capture"', script)
        record_consents(self.ann, CONSENT_KINDS)
        script = self.ann_client.get(self.here).content.decode()
        script = script[script.index('id="time-zone-capture"'):]
        script = script[:script.index("</script>")]
        fetch = script.index("fetch(")
        saved = script.index("response.status === 204")
        mark = script.index('sessionStorage.setItem("meYouTimeZoneSent"')
        self.assertLess(fetch, saved)
        self.assertLess(saved, mark)  # A redirect, an error or no network: it tries again on the next page.


class SettingsTests(Setup):
    def test_your_time_zone_in_account_settings(self):
        self.ann.time_zone = "Africa/Lagos"
        self.ann.save()
        html = squash(self.ann_client.get(f"{self.here}settings/").content.decode())
        self.assertIn('id="your-time-zone"', html)
        self.assertIn('value="Africa/Lagos"', html)
        self.assertIn(f'action="{CAPTURE}"', html)

    def test_changing_your_time_zone(self):
        self.ann.time_zone = "Africa/Lagos"
        self.ann.save()
        response = self.ann_client.post(CAPTURE, {"zone": "Europe/London", "set": "1",
                                                  "next": f"{self.here}settings/"})
        self.assertRedirects(response, f"{self.here}settings/", fetch_redirect_response=False)
        self.reload()
        self.assertEqual(self.ann.time_zone, "Europe/London")
        self.assertEqual(self.couple.day_zone, "")  # The space's is set on its own.

    def test_a_bad_choice_in_settings_says_so(self):
        response = self.ann_client.post(CAPTURE, {"zone": "Lagos", "set": "1", "next": f"{self.here}settings/"},
                                        follow=True)
        self.assertContains(response, "Choose a time zone from the list")
        self.reload()
        self.assertEqual(self.ann.time_zone, "")

    def test_set_never_redirects_off_site(self):
        response = self.ann_client.post(CAPTURE, {"zone": "Europe/London", "set": "1",
                                                  "next": "https://evil.example/"})
        self.assertRedirects(response, "/settings/", fetch_redirect_response=False)

    def test_the_space_day_shown_to_both(self):
        self.couple.day_zone = "Africa/Lagos"
        self.couple.save()
        for client in (self.ann_client, self.ben_client):
            html = squash(client.get(f"{self.here}settings/").content.decode())
            self.assertIn('id="space-day"', html)
            self.assertIn("starts at 4am Lagos time", html)
            self.assertIn('value="set_day_zone"', html)

    def test_either_member_changes_the_space_zone(self):
        response = self.ben_client.post(self.here, {"action": "set_day_zone", "zone": "Asia/Tokyo",
                                                    "next": f"{self.here}settings/"})
        self.assertRedirects(response, f"{self.here}settings/", fetch_redirect_response=False)
        self.reload()
        self.assertEqual(self.couple.day_zone, "Asia/Tokyo")
        self.assertEqual(self.ben.time_zone, "")  # Their own stays as it was.

    def test_a_bad_space_zone_changes_nothing(self):
        self.couple.day_zone = "Africa/Lagos"
        self.couple.save()
        response = self.ann_client.post(self.here, {"action": "set_day_zone", "zone": "Nowhere",
                                                    "next": f"{self.here}settings/"}, follow=True)
        self.assertContains(response, "Choose a time zone from the list")
        self.reload()
        self.assertEqual(self.couple.day_zone, "Africa/Lagos")

    def test_outsiders_cannot_change_a_space_zone(self):
        cy = get_user_model().objects.create_user(email="cy@example.com", password=PASSWORD)
        response = client_for(cy).post(self.here, {"action": "set_day_zone", "zone": "Asia/Tokyo"})
        self.assertEqual(response.status_code, 404)
        self.reload()
        self.assertEqual(self.couple.day_zone, "")


class SpaceZoneNoticeTests(Setup):
    """When one member changes the space's day, the other gets an in-app
    notice, never a push (owner, 2026-12-02)."""

    def change(self, client, zone):
        with patch("notifications.push.notify_user") as push, self.captureOnCommitCallbacks(execute=True):
            client.post(self.here, {"action": "set_day_zone", "zone": zone, "next": f"{self.here}settings/"})
        return push

    def test_the_other_member_sees_who_changed_it_and_to_what(self):
        push = self.change(self.ben_client, "Europe/London")
        push.assert_not_called()
        notes = notifications.recent(self.ann, self.couple)
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["text"], "Ben changed this space's day to start at 4am London time")
        self.assertEqual(notes[0]["url"], f"{self.here}settings/#space-day")
        self.assertIn("Ben changed this space&#x27;s day to start at 4am London time",
                      self.ann_client.get(self.here).content.decode())
        self.assertEqual(notifications.recent(self.ben, self.couple), [])  # Not the one who changed it.

    def test_in_a_friends_space_too(self):
        cy, dee = (get_user_model().objects.create_user(email=e, password=PASSWORD, display_name=n)
                   for e, n in (("cy@example.com", "Cy"), ("dee@example.com", "")))
        friends = couples.create_space(cy, "friends")
        couples.redeem_invitation(dee, couples.create_invitation(cy, friends))
        with patch("notifications.push.notify_user") as push, self.captureOnCommitCallbacks(execute=True):
            client_for(cy).post(f"/s/{friends.pk}/", {"action": "set_day_zone", "zone": "Asia/Tokyo"})
        self.assertEqual([n["text"] for n in notifications.recent(dee, friends)],
                         ["Cy changed this space's day to start at 4am Tokyo time"])
        with patch("notifications.push.notify_user") as push2, self.captureOnCommitCallbacks(execute=True):
            client_for(dee).post(f"/s/{friends.pk}/", {"action": "set_day_zone", "zone": "Africa/Lagos"})
        push.assert_not_called()
        push2.assert_not_called()
        # Without a name: never the email address.
        self.assertEqual([n["text"] for n in notifications.recent(cy, friends)],
                         ["Your friend changed this space's day to start at 4am Lagos time"])
        # Dee's own change replaces the notice about Cy's, which would now be wrong.
        self.assertEqual(notifications.recent(dee, friends), [])

    def test_nothing_when_nothing_changed(self):
        Couple.objects.filter(pk=self.couple.pk).update(day_zone="Europe/London")
        self.change(self.ben_client, "europe/london")  # The same zone.
        self.change(self.ben_client, "Nowhere")  # Refused.
        self.assertEqual(notifications.recent(self.ann, self.couple), [])

    def test_the_browser_filling_it_in_is_not_a_change(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.ann_client.post(CAPTURE, {"zone": "Africa/Lagos"})
        self.assertEqual(notifications.recent(self.ben, self.couple), [])

    def test_the_notice_shows_the_zone_as_it_is_now(self):
        self.change(self.ben_client, "Europe/London")
        notifications.mark_read(self.ann)  # Read, then changed again: still one notice.
        self.change(self.ben_client, "Asia/Tokyo")
        notes = notifications.recent(self.ann, self.couple)
        self.assertEqual([n["text"] for n in notes], ["Ben changed this space's day to start at 4am Tokyo time"])
        self.assertTrue(notes[0]["unread"])


class ExportTests(Setup):
    def test_both_zones_are_in_the_download(self):
        self.ann.time_zone = "Europe/London"
        self.ann.save()
        self.couple.day_zone = "Africa/Lagos"
        self.couple.save()
        data = json.loads(json.dumps(export_for(self.ann)))
        self.assertEqual(data["account"]["time_zone"], "Europe/London")
        self.assertEqual(data["spaces"][0]["day_time_zone"], "Africa/Lagos")

    def test_unknown_is_null(self):
        data = export_for(self.ben)
        self.assertIsNone(data["account"]["time_zone"])
        self.assertIsNone(data["spaces"][0]["day_time_zone"])
