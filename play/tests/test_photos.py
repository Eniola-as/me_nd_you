"""Photos on wins and thank-yous (play.photos): only the picture itself is
kept, encrypted, for the two members, and it goes with its note."""

import json
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase, override_settings

from accounts.export import export_for
from chat import crypto
from chat.tests import make_couple, with_chat_key
from notifications.models import Notification
from play import notes, photos
from play.models import NotePhoto, SpaceNote


def part(marker, body):
    return bytes([0xFF, marker]) + (len(body) + 2).to_bytes(2, "big") + body


def jpeg(width=40, height=30, extra=b"", tail=b"", frame=0xC0, scan=b"\x12\xff\x00\x34\xff\xd0\x56"):
    """The parts of a JPEG, in order; `extra` goes near the start."""
    size = b"\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big") + b"\x01\x01\x11\x00"
    return (b"\xff\xd8" + extra + part(0xDB, b"\x00" + b"\x10" * 64) + part(frame, size) + part(0xC4, b"\x00" + b"\x00" * 16)
            + part(0xDA, b"\x01\x01\x00\x00\x3f\x00") + scan + b"\xff\xd9" + tail)


class CleanTests(SimpleTestCase):
    def test_only_the_picture_is_kept(self):
        hidden = part(0xE1, b"Exif\x00\x00GPS 6.45N 3.39E") + part(0xFE, b"a comment") + part(0xE0, b"JFIF") + part(0xED, b"IPTC")
        self.assertEqual(photos.clean(jpeg(extra=hidden, tail=b"<script>PK\x03\x04")), jpeg())

    def test_progressive_pictures_with_several_scans(self):
        more = jpeg(frame=0xC2, scan=b"\x01" + part(0xFE, b"note") + part(0xC4, b"\x00" + b"\x00" * 16)
                    + part(0xDA, b"\x01\x01\x00\x00\x3f\x00") + b"\x02")
        cleaned = photos.clean(more)
        self.assertNotIn(b"note", cleaned)
        self.assertEqual(cleaned.count(b"\xff\xda"), 2)

    def test_anything_else_is_refused(self):
        good = jpeg()
        for name, data in {
            "nothing": b"", "png": b"\x89PNG\r\n\x1a\n" + b"0" * 50, "page": b"<html></html>", "cut short": good[:-2], "half": good[:90],
            "no picture": b"\xff\xd8\xff\xd9", "scan first": b"\xff\xd8" + part(0xDA, b"\x01") + b"\x01\xff\xd9",
            "too wide": jpeg(width=5000), "no height": jpeg(height=0), "two sizes": jpeg(extra=part(0xC0, b"\x08\x00\x10\x00\x10\x01\x01\x11\x00")),
            "odd kind": jpeg(frame=0xC3), "too big": good + b"0" * photos.MAX_BYTES, "bad length": b"\xff\xd8\xff\xdb\x00\x01" + good[2:],
        }.items():
            with self.subTest(name), self.assertRaises(photos.PhotoError):
                photos.clean(data)


@with_chat_key
class PhotoTests(TestCase):
    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.ann_web, self.ben_web = Client(), Client()
        self.ann_web.force_login(self.ann)
        self.ben_web.force_login(self.ben)
        self.url = f"/s/{self.couple.pk}/moments/"

    def share(self, data=None, client=None, **post):
        file = SimpleUploadedFile("IMG_2041.jpg", jpeg() if data is None else data, content_type="image/jpeg")
        return (client or self.ann_web).post(self.url, {"action": "win", "text": "The beach!", "photo": file, **post})

    def test_the_two_of_them_see_it_and_nobody_else(self):
        self.share(jpeg(extra=part(0xE1, b"Exif GPS")))
        note, photo = SpaceNote.objects.get(), NotePhoto.objects.get()
        self.assertNotIn(jpeg()[:20], bytes(photo.data))  # Encrypted.
        self.assertEqual(photo.size, len(photo.data))
        here = f"{self.url}{note.pk}/photo/"
        self.assertContains(self.ben_web.get(self.url), f'src="{here}"')
        for web in (self.ann_web, self.ben_web):
            response = web.get(here)
            self.assertEqual((response.content, response["Content-Type"]), (jpeg(), "image/jpeg"))
            self.assertEqual((response["Cache-Control"], response["X-Content-Type-Options"]), ("no-store", "nosniff"))
        other, (cy, _) = make_couple("cy@example.com", "di@example.com")
        outsider = Client()
        outsider.force_login(cy)
        self.assertEqual(outsider.get(here).status_code, 404)
        self.assertEqual(outsider.get(f"/s/{other.pk}/moments/{note.pk}/photo/").status_code, 404)
        self.assertEqual(Client().get(here).status_code, 302)
        self.assertNotIn("2041", json.dumps(list(Notification.objects.values_list("kind", "mode"))))

    def test_it_goes_with_its_note(self):
        self.share()
        self.ben_web.post(self.url, {"action": "delete_note", "id": SpaceNote.objects.get().pk})
        self.assertFalse(NotePhoto.objects.exists())

    def test_a_refused_photo_sends_nothing_and_keeps_the_words(self):
        response = self.share(b"not a picture")
        self.assertContains(response, "The beach!</textarea>", status_code=400)
        self.assertContains(response, "couldn&#x27;t be read", status_code=400)
        self.assertFalse(SpaceNote.objects.exists())
        self.assertFalse(Notification.objects.exists())

    def test_limits_for_the_space_and_for_the_database(self):
        with mock.patch.object(photos, "SPACE_PHOTOS", 1):
            self.share()
            self.assertContains(self.share(), "Your space holds 1 photos", status_code=400)
        with override_settings(PHOTOS_TOTAL_MB=0):
            self.assertContains(self.share(), "Photos are full for now", status_code=400)
            notes.send(self.ann, self.couple, "win", "Words still go.")
        self.assertEqual((SpaceNote.objects.count(), NotePhoto.objects.count()), (2, 1))

    def test_your_download_has_your_photos_only(self):
        self.share()
        self.assertIn("your_photo_jpeg_base64", export_for(self.ann)["spaces"][0]["your_notes"][0])
        self.assertNotIn("photo", json.dumps(export_for(self.ben)["spaces"][0]["your_notes"]))

    def test_a_new_key_covers_photos_too(self):
        from cryptography.fernet import Fernet
        from django.conf import settings

        self.share()
        new = Fernet.generate_key().decode()
        with override_settings(CHAT_ENCRYPTION_KEYS=[new, *settings.CHAT_ENCRYPTION_KEYS]):
            call_command("rotate_chat_keys", verbosity=0)
        with override_settings(CHAT_ENCRYPTION_KEYS=[new]):
            self.assertEqual(crypto.decrypt_bytes(NotePhoto.objects.get().data), jpeg())
