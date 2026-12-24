"""Emoji Decoder keeps the device's own emoji; only a device that can't draw
them (a flag comes out as two letters, as on Windows) gets Google's Noto
images, served by the app itself (owner, 2026-11-29)."""

import csv
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase, TestCase

from couples.test_space_isolation import couple_space, make_user, signed_in
from game.emoji import image_keys, noto_url

NOTO = Path(settings.BASE_DIR) / "static" / "emoji" / "noto"
PUZZLES = Path(settings.BASE_DIR) / "game" / "data" / "emoji_puzzles.tsv"
# Shown by the page itself: the round end and the game end.
PAGE_EMOJI = ["\U0001F389", "\U0001F3C6"]


class ImageKeyTests(SimpleTestCase):
    def test_each_emoji_gets_one_image_and_variation_marks_are_dropped(self):
        for text, keys in [
            ("\U0001F981\U0001F451", ["1f981", "1f451"]),  # The Lion King
            ("❄️\U0001F478\U0001F3FC\U0001F478\U0001F3FC", ["2744", "1f478-1f3fc", "1f478-1f3fc"]),
            ("⛰️\U0001FAA8\U0001F1F3\U0001F1EC", ["26f0", "1faa8", "1f1f3-1f1ec"]),  # Zuma Rock
            ("\U0001F400\U0001F468‍\U0001F373", ["1f400", "1f468-200d-1f373"]),  # Ratatouille
            ("\U0001F3C3‍♂️4️⃣2️⃣", ["1f3c3-200d-2642", "34-20e3", "32-20e3"]),
            ("\U0001F469\U0001F3FE" + "\U0001F466\U0001F3FE" * 5, ["1f469-1f3fe"] + ["1f466-1f3fe"] * 5),
            ("⛰\U0001FAA8", ["26f0", "1faa8"]),  # The same without the variation mark.
            ("\U0001F44D½", ["1f44d"]),  # Better half: "½" isn't an emoji, it stays text.
            ("Round 3 · Team 12 – 50% …", []),
        ]:
            with self.subTest(text):
                self.assertEqual(image_keys(text), keys)

    def test_noto_file_names(self):
        base = "https://raw.githubusercontent.com/googlefonts/noto-emoji/v2.051"
        self.assertEqual(noto_url("1f981"), f"{base}/svg/emoji_u1f981.svg")
        self.assertEqual(noto_url("34-20e3"), f"{base}/svg/emoji_u0034_20e3.svg")
        self.assertEqual(noto_url("1f3c3-200d-2642"), f"{base}/svg/emoji_u1f3c3_200d_2642.svg")
        self.assertEqual(noto_url("1f1f3-1f1ec"), f"{base}/third_party/region-flags/waved-svg/emoji_u1f1f3_1f1ec.svg")


class ImageFileTests(SimpleTestCase):
    def test_every_puzzle_emoji_has_an_image(self):
        with PUZZLES.open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file, delimiter="\t"))
        self.assertEqual(len(rows), 514)
        missing = sorted({f"{key} ({row['answer']})" for row in rows for key in image_keys(row["emoji"])
                          if not (NOTO / f"{key}.svg").is_file()})
        self.assertEqual(missing, [], "run: python manage.py fetch_emoji_images")

    def test_the_pages_own_emoji_have_images(self):
        for text in PAGE_EMOJI:
            for key in image_keys(text):
                with self.subTest(key):
                    self.assertTrue((NOTO / f"{key}.svg").is_file())

    def test_the_images_are_plain_svg(self):
        for path in NOTO.glob("*.svg"):
            text = path.read_text(encoding="utf-8").lower()
            with self.subTest(path.name):
                self.assertIn("<svg", text)
                for unsafe in ("<script", "<foreignobject", "javascript:", 'href="http', "@import"):
                    self.assertNotIn(unsafe, text)

    def test_the_licences_ship_with_them(self):
        # Noto's images are Apache 2.0 (svg/LICENSE; the root LICENSE is the
        # font's OFL); its flags are public domain (region-flags/LICENSE).
        self.assertIn("Apache License", (NOTO / "LICENSE").read_text(encoding="utf-8"))
        self.assertIn("Public Domain", (NOTO / "LICENSE-flags").read_text(encoding="utf-8"))


@mock.patch("play.modes.notify")
class PageTests(TestCase):
    def test_the_play_page_draws_emoji_with_the_images(self, _):
        ann, ben = make_user("ann@example.com"), make_user("ben@example.com")
        space = couple_space(ann, ben)
        html = signed_in(ann).get(f"/s/{space.pk}/play/?mode=emoji").content.decode()
        self.assertIn("js/emoji-images.js", html)
        self.assertIn('data-emoji-images="/static/emoji/noto/"', html)

    def test_native_emoji_by_default_and_no_image_is_loaded_up_front(self, _):
        # The owner (2026-11-29): the device's own emoji stay the default; the
        # script's check decides, and only then are images fetched one by one.
        ann, ben = make_user("ann@example.com"), make_user("ben@example.com")
        space = couple_space(ann, ben)
        html = signed_in(ann).get(f"/s/{space.pk}/play/?mode=emoji").content.decode()
        self.assertIn("window.emojiImages.draw(", html)
        self.assertNotIn("window.emojiImages.render(", html)
        # No <img> or preload of any image: only the small picture in "How to play".
        how = html[html.index('id="guide-modal"'):]
        how = how[:how.index("</dialog>")]
        self.assertEqual(html.count("emoji/noto/1"), how.count("emoji/noto/1"))
        self.assertNotIn('rel="preload" href="/static/emoji', html)
