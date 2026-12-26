"""The pictures that go with a shared link (play.links): 1200 x 630, the shape
WhatsApp and the others show big. Drawn here in plain Python, with no
imaging library: a ground made beforehand (play/pictures.dat, with the
letters of our font as they look at five sizes), words laid on its flat
parts, and for Draw & Guess the drawing itself. A picture is one byte a
pixel, each a colour in a palette of 256."""

import base64
import json
import math
import struct
import unicodedata
import zlib
from functools import lru_cache
from pathlib import Path

WIDTH, HEIGHT = 1200, 630
SHADES = 15  # How many steps a letter's edge has, from the ground to the ink.
# The pens of static/js/sketch.js: the same colours, widths and square of 256.
PAPER = "#fff7ec"
PENS = ["#25213d", "#de3148", "#2f7fd1", "#2e9e5b", "#e0a100", "#8a5a3c", PAPER]
PEN_WIDTHS = [3, 7, 16]


@lru_cache(maxsize=1)
def _made():
    return json.loads(zlib.decompress((Path(__file__).parent / "pictures.dat").read_bytes()))


@lru_cache(maxsize=512)
def _glyph(size, letter):
    """(how far the next one starts, its width, its shades row by row)."""
    glyphs = _made()["letters"][size]["glyphs"]
    if letter not in glyphs:
        plain = unicodedata.normalize("NFKD", letter)[:1]
        letter = plain if plain in glyphs else ""
    if not letter:
        return 0, 0, b""
    ahead, width, shades = glyphs[letter]
    return ahead, width, zlib.decompress(base64.b64decode(shades))


def length(size, text):
    return sum(_glyph(size, letter)[0] for letter in text)


def _rgb(colour):
    return [int(colour[i:i + 2], 16) for i in (1, 3, 5)]


class Picture:
    def __init__(self, ground):
        made = _made()["bases"][ground]
        self.palette = [list(rgb) for rgb in made["palette"]]
        self.pixels = bytearray(zlib.decompress(base64.b64decode(made["pixels"])))
        self._ramps = {}

    def ramp(self, ground, ink):
        """The palette's places for the colours from `ground` to `ink`."""
        if (ground, ink) not in self._ramps:
            a, b = _rgb(ground), _rgb(ink)
            first = len(self.palette)
            self.palette += [[round(x + (y - x) * step / SHADES) for x, y in zip(a, b)] for step in range(SHADES + 1)]
            self._ramps[ground, ink] = first
        return self._ramps[ground, ink]

    def words(self, x, y, size, text, ink, ground, align="left"):
        """One line, its baseline at y, on a flat `ground`."""
        first = self.ramp(ground, ink)
        letters = _made()["letters"][size]
        if align == "center":
            x -= length(size, text) / 2
        top = y - letters["ascent"]
        shades = bytes([0, *range(first + 1, first + SHADES + 1), *([0] * (255 - SHADES))])  # 0: leave what's there.
        for letter in text:
            ahead, width, glyph = _glyph(size, letter)
            left = round(x)
            for row in range(letters["height"] if width else 0):
                line = glyph[row * width:(row + 1) * width]
                if not any(line) or not 0 <= top + row < HEIGHT:
                    continue
                at = (top + row) * WIDTH + left
                under = self.pixels[at:at + width]
                self.pixels[at:at + width] = bytes(new or old for new, old in zip(line.translate(shades), under))
            x += ahead

    def box(self, x, y, width, height, ink):
        place = self.ramp(ink, ink)
        for row in range(y, y + height):
            self.pixels[row * WIDTH + x:row * WIDTH + x + width] = bytes([place]) * width

    def drawing(self, x, y, side, strokes):
        """Somebody's pen strokes on the paper, twice as big and then halved,
        so the lines come out smooth."""
        big = side * 2
        sheet = bytearray([6]) * (big * big)  # 6: the paper, and the rubber.
        scale = big / 256
        for stroke in strokes:
            text, pen = stroke["p"], stroke["c"]
            points = [((int(text[i:i + 2], 16) + 0.5) * scale, (int(text[i + 2:i + 4], 16) + 0.5) * scale)
                      for i in range(0, len(text), 4)]
            half = PEN_WIDTHS[stroke["w"]] * scale / 2
            disc = [(dy, math.sqrt(half * half - dy * dy)) for dy in range(-int(half), int(half) + 1)]
            for (ax, ay), (bx, by) in zip(points, points[1:] or points):
                steps = max(1, math.ceil(math.hypot(bx - ax, by - ay) / max(1, half / 2)))
                for step in range(steps + 1):
                    cx, cy = ax + (bx - ax) * step / steps, ay + (by - ay) * step / steps
                    for dy, wide in disc:
                        row = int(cy) + dy
                        if 0 <= row < big:
                            left, right = max(0, int(cx - wide)), min(big, int(cx + wide) + 1)
                            sheet[row * big + left:row * big + right] = bytes([pen]) * (right - left)
        ramps = [self.ramp(PAPER, colour) for colour in PENS]
        mixes = {}

        def mix(four):
            pen = min(four)  # Paper is the highest: a line's edge takes the line's colour.
            share = sum(1 for each in four if each == pen)
            return ramps[pen] + round(SHADES * share / 4)

        for row in range(side):
            above, below = sheet[2 * row * big:(2 * row + 1) * big], sheet[(2 * row + 1) * big:(2 * row + 2) * big]
            line = bytearray(side)
            for column, four in enumerate(zip(above[::2], above[1::2], below[::2], below[1::2])):
                if four not in mixes:
                    mixes[four] = mix(four)
                line[column] = mixes[four]
            at = (y + row) * WIDTH + x
            self.pixels[at:at + side] = line

    def png(self):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        rows = b"".join(b"\0" + self.pixels[row * WIDTH:(row + 1) * WIDTH] for row in range(HEIGHT))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 3, 0, 0, 0))
                + chunk(b"PLTE", bytes(value for rgb in self.palette[:256] for value in rgb))
                + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


def _lines(size, text, width):
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if lines[-1] and length(size, longer) > width:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines


def fitted(text, width, sizes, most):
    """(size, lines): the biggest size at which it fits in so many lines; at
    the smallest, what doesn't fit ends in "…"."""
    for size, step in sizes:
        lines = _lines(size, text, width)
        if len(lines) <= most and all(length(size, line) <= width for line in lines):
            return size, step, lines
    kept = lines[:most]
    while kept[-1] and length(size, kept[-1] + "…") > width:
        kept[-1] = kept[-1][:-1]
    if len(lines) > most or kept[-1] != lines[len(kept) - 1]:
        kept[-1] += "…"
    return size, step, kept


GROUNDS = {"red": "#de3148", "purple": "#4a2f8f", "green": "#17614a"}
BIG = (("b84", 92), ("b68", 78), ("b54", 64))


def question(text, under, pill, ground):
    """A question, a line under it and a yellow tag."""
    picture, colour = Picture(ground), GROUNDS[ground]
    size, step, lines = fitted(text, 630, BIG + (("b42", 52),), 3 if len(text) < 70 else 4)
    y = {"b84": 140, "b68": 125, "b54": 110}.get(size, 100)
    for line in lines:
        picture.words(70, y, size, line, "#ffffff", colour)
        y += step
    for line in _lines("r44", under, 610)[:2 if len(lines) < 3 else 1]:
        picture.words(70, y + 6, "r44", line, "#ffffff", colour)
        y += 54
    picture.words(290, 540, "b42", pill, "#1a1400", "#ffc857", align="center")
    return picture.png()


def either(a, b, pill):
    """Two sides to pick from."""
    picture = Picture("would")
    for text, middle, colour in ((a, 275, "#2b2326"), (b, 925, "#de3148")):
        size, step, lines = fitted(text, 440, BIG[1:] + (("b42", 50),), 4)
        y = 285 - (len(lines) - 1) * step // 2
        for line in lines:
            picture.words(middle, y, size, line, "#ffffff", colour, align="center")
            y += step
    picture.words(600, 551, "b42", pill, "#1d1a1b", "#ffffff", align="center")
    return picture.png()


def drawn(strokes, letters, tries):
    """A drawing, and a dash for each letter of what it is."""
    picture = Picture("draw")
    picture.drawing(70, 60, 500, strokes)
    x, y = 650, 400
    for word in letters:
        if x > 650 and x + word * 42 > 1140:
            x, y = 650, y + 60
        for _ in range(min(word, 11)):
            picture.box(x, y, 32, 10, "#1a1400")
            x += 42
        x += 26
    picture.words(650, 520, "r44", f"{sum(letters)} letters, {tries} tries", "#1a1400", "#ffc857")
    return picture.png()
