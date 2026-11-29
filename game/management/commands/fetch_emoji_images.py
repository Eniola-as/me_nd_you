"""Fetch the Noto image of every emoji the game shows (owner, 2026-11-29).

Run it after adding puzzles: it downloads only the images that are missing
into static/emoji/noto/, from Noto's pinned release, and refuses any file
that isn't a plain SVG. The images are committed, so a deploy needs no
network. Noto's images are Apache 2.0 (LICENSE beside them); its flag
images are in the public domain (LICENSE-flags).
"""

import csv
import urllib.request
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from game.emoji import NOTO_RELEASE, image_keys, noto_url

PUZZLES = Path(settings.BASE_DIR) / "game" / "data" / "emoji_puzzles.tsv"
OUT = Path(settings.BASE_DIR) / "static" / "emoji" / "noto"
PAGE_EMOJI = "\U0001F389\U0001F3C6"  # The round end and the game end.
UNSAFE = ("<script", "<foreignobject", "javascript:", 'href="http', "@import")


def _download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "me-and-you-emoji-fetch/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


class Command(BaseCommand):
    help = "Download the Noto images for the puzzles' emoji that aren't in static/emoji/noto/ yet."

    def handle(self, *args, **options):
        with PUZZLES.open(encoding="utf-8", newline="") as file:
            texts = [row["emoji"] for row in csv.DictReader(file, delimiter="\t")]
        keys = sorted({key for text in [*texts, PAGE_EMOJI] for key in image_keys(text)})
        OUT.mkdir(parents=True, exist_ok=True)
        # The images' Apache licence is svg/LICENSE (the root LICENSE is the font's OFL).
        for name, source in [("LICENSE", "svg/LICENSE"), ("LICENSE-flags", "third_party/region-flags/LICENSE")]:
            if not (OUT / name).exists():
                (OUT / name).write_bytes(_download(f"{NOTO_RELEASE}/{source}"))
        missing = [key for key in keys if not (OUT / f"{key}.svg").is_file()]
        failed = []
        for key in missing:
            try:
                data = _download(noto_url(key))
            except OSError as error:
                failed.append(f"{key} ({error})")
                continue
            text = data.decode("utf-8", errors="replace").lower()
            if "<svg" not in text or any(part in text for part in UNSAFE):
                failed.append(f"{key} (not a plain SVG)")
                continue
            (OUT / f"{key}.svg").write_bytes(data)
        self.stdout.write(f"Emoji images: {len(keys)} needed, {len(missing) - len(failed)} fetched, "
                          f"{len(keys) - len(missing)} already there.")
        if failed:
            raise CommandError("Couldn't fetch: " + "; ".join(failed))
