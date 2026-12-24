"""Photos on wins and thank-yous (owner, 2026-12-24). The page makes the
picture small before it is sent (static/js/photo-pick.js); what arrives is
still untrusted, so the server checks it itself:

- Only a JPEG, rebuilt from the parts needed to draw it. Everything else in
  the file is dropped: where and when it was taken, the camera, comments,
  hidden previews and anything after the end.
- Limits on its size on disk and on screen, for the other person's phone.

It's encrypted like the note's words, shown only to the two members, never
in an alert, and deleted with its note."""

from django.conf import settings
from django.db.models import Sum

from chat import crypto

from .models import NotePhoto

MAX_BYTES = 300_000  # The page aims for 200,000.
MAX_SIDE = 1_600  # Pixels; the page sends up to 1,280.
SPACE_PHOTOS = 60  # In one space at a time.

SOI, EOI, SOS, COM, APP0, ADOBE, APP15 = 0xD8, 0xD9, 0xDA, 0xFE, 0xE0, 0xEE, 0xEF
FRAMES = {0xC0, 0xC1, 0xC2}  # Baseline, extended and progressive: what every browser draws.
OTHER_FRAMES = {0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


class PhotoError(Exception):
    pass


NOT_A_PHOTO = "That photo couldn't be read. Try another one."


def clean(data):
    """The same picture with only what's needed to draw it. Raises PhotoError
    for anything that isn't a complete JPEG within the limits."""
    if len(data) > MAX_BYTES:
        raise PhotoError("That photo is too big. Try another one.")
    if data[:2] != b"\xff\xd8":
        raise PhotoError(NOT_A_PHOTO)
    out, at, framed, drawn = bytearray(data[:2]), 2, False, False
    while True:
        while data[at:at + 2] == b"\xff\xff":  # Padding.
            at += 1
        if at + 2 > len(data) or data[at] != 0xFF:
            raise PhotoError(NOT_A_PHOTO)
        marker = data[at + 1]
        if marker == EOI:
            if not (framed and drawn):
                raise PhotoError(NOT_A_PHOTO)
            return bytes(out + b"\xff\xd9")
        length = int.from_bytes(data[at + 2:at + 4], "big")
        part = data[at:at + 2 + length]
        if length < 2 or len(part) != length + 2 or marker in OTHER_FRAMES or marker in (0, SOI):
            raise PhotoError(NOT_A_PHOTO)
        if marker in FRAMES:
            height, width = int.from_bytes(part[5:7], "big"), int.from_bytes(part[7:9], "big")
            if framed or not 0 < height <= MAX_SIDE or not 0 < width <= MAX_SIDE:
                raise PhotoError("That photo is too big. Try another one." if height and width and not framed else NOT_A_PHOTO)
            framed = True
        if marker != COM and (marker == ADOBE or not APP0 <= marker <= APP15):
            out += part
        at += len(part)
        if marker == SOS:  # The picture itself, up to the next real marker.
            end = at
            while True:
                end = data.find(b"\xff", end)
                if end == -1 or end + 1 >= len(data):
                    raise PhotoError(NOT_A_PHOTO)
                if data[end + 1] == 0 or 0xD0 <= data[end + 1] <= 0xD7:
                    end += 2
                else:
                    break
            out += data[at:end]
            at, drawn = end, framed


def prepare(upload):
    """An uploaded file as it will be stored, or None if there wasn't one."""
    if not upload:
        return None
    if upload.size > MAX_BYTES:
        raise PhotoError("That photo is too big. Try another one.")
    return crypto.encrypt_bytes(clean(upload.read()))


def room_for(couple, blob):
    """Whether it fits: in this space, and in what the database has room for
    (settings.PHOTOS_TOTAL_MB), so photos can never stop the app."""
    if NotePhoto.objects.filter(note__couple=couple).count() >= SPACE_PHOTOS:
        raise PhotoError(f"Your space holds {SPACE_PHOTOS} photos. Delete an older one to add this.")
    held = NotePhoto.objects.aggregate(total=Sum("size"))["total"] or 0
    if held + len(blob) > settings.PHOTOS_TOTAL_MB * 1_000_000:
        raise PhotoError("Photos are full for now. You can still send the words.")


def attach(note, blob):
    NotePhoto.objects.create(note=note, data=blob, size=len(blob))


def read(couple, note_id):
    """The picture for a member of this space (the caller checks that), or None."""
    photo = NotePhoto.objects.filter(note__couple=couple, note_id=note_id).first()
    return crypto.decrypt_bytes(photo.data) if photo else None
